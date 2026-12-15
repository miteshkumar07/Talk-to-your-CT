// Following a scan that is being processed, by asking the server for its status again and again.

export const PROCESSING_STAGES = ["starting", "preprocess", "segment", "organ_index", "report", "findings"];

/** The session to follow after a page reload: the one in the address if it is processing, else the first. */
export function processingSession(sessions: { id: string; stage: string }[], wanted: string): string | null {
  const busy = sessions.filter((s) => PROCESSING_STAGES.includes(s.stage));
  return (busy.find((s) => s.id === wanted) ?? busy[0])?.id ?? null;
}

/** The server did not answer several times in a row. The scan itself may still be fine. */
export class LostContact extends Error {}

type Options<S> = {
  onStatus: (s: S) => void;
  alive: () => boolean; // false: nobody is watching any more
  wait: (failures: number) => Promise<unknown>;
  maxFailures?: number;
};

/** True when the scan is ready, false when nobody watches any more. Throws if processing failed or contact is lost. */
export async function followStatus<S extends { stage: string; error: string | null }>(
  getStatus: () => Promise<S>,
  { onStatus, alive, wait, maxFailures = 8 }: Options<S>,
): Promise<boolean> {
  let failures = 0; // in a row
  while (alive()) {
    let st: S | null = null;
    try {
      st = await getStatus();
      failures = 0;
    } catch (e) {
      if (++failures >= maxFailures) throw new LostContact((e as Error).message);
    }
    if (!alive()) return false;
    if (st) {
      onStatus(st);
      if (st.stage === "error") throw new Error(st.error || "processing failed");
      if (st.stage === "ready") return true;
    }
    await wait(failures);
  }
  return false;
}
