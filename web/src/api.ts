// Types and calls for the local FastAPI server (backend/app/main.py). Everything stays on this Mac.

import { HttpError } from "./lib/text.ts";

export type SessionInfo = { id: string; stage: string };

export type Status = {
  session_id: string;
  stage: string; // starting | preprocess | segment | organ_index | report | findings | ready | error
  error: string | null;
  stage_running_s?: number;
  done_s?: Record<string, number>;
  segment_peak_rss_gb?: number;
  num_organs?: number;
  has_ct?: boolean;
  has_seg?: boolean;
  has_findings?: boolean;
};

export type Organ = {
  label_id: number;
  display_name?: string;
  volume_ml?: number;
  centroid_mm?: number[];
  centroid_vox?: number[];
};
export type Organs = Record<string, Organ>;

export type Sentence = { id: string; section: string; text: string };
export type ImpressionLine = { id: string; region: string; text: string };
export type Report = { sentences?: Sentence[]; impression?: ImpressionLine[]; sections?: Record<string, string>; text?: string };

export type FindingItem = {
  kind: "focal" | "organ" | "text" | string;
  name: string;
  organs?: string[];
  size_mm?: number | null;
  ids: string[];
  text?: string;
  label?: number; // set when VoxTell's mark passed the checks: value in findings.nii.gz
  status?: string;
  ml?: number;
  centre_vox?: number[];
  message?: string;
};
export type FindingCard = { title: string; section: string; primary: boolean; items: number[] };
export type Findings = { cards?: FindingCard[]; items: FindingItem[]; error?: string | null };

export type Quote = { id: string; text: string };

export type Summary = {
  text?: string;
  notable_ids?: string[];
  quotes?: Quote[];
  cached?: boolean;
  stats?: { latency_s?: number };
};

export type ChatTurn = {
  answer: { answer: string; uncertainty_note?: string | null; organs?: string[]; report_evidence?: string[] };
  evidence_quotes?: Quote[];
  banned_phrases?: string[];
  stats?: {
    model_call?: boolean;
    latency_s?: number;
    generation_tokens?: number;
    generation_tps?: number;
    mlx_peak_gb?: number;
    network_calls?: number;
    attempts?: number;
  };
  ui_action?: { type?: string; organ_key?: string; organ_keys?: string[]; finding_items?: number[] | null; reason?: string };
};

export type Started = { session_id: string; upload_s?: number };

// The JSON answer, or an HttpError with the server's own explanation ("detail").
async function readJSON<T>(r: Response): Promise<T> {
  const body = await r.json().catch(() => null);
  if (!r.ok) throw new HttpError(r.status, body);
  if (body === null) throw new Error("the server's answer could not be read");
  return body as T;
}

const getJSON = async <T>(url: string, signal?: AbortSignal) => readJSON<T>(await fetch(url, { signal }));

export const api = {
  sessions: () => getJSON<{ sessions: SessionInfo[] }>("/api/sessions").then((d) => d.sessions || []),
  // a server that hangs counts as a failed check
  status: (id: string) => getJSON<Status>(`/api/sessions/${id}/status`, AbortSignal.timeout(10_000)),
  summary: (id: string) => getJSON<Summary>(`/api/sessions/${id}/summary`),

  // Deletes a failed or unfinished session (the server refuses while it is being processed).
  remove: async (id: string) => void (await readJSON(await fetch(`/api/sessions/${encodeURIComponent(id)}`, { method: "DELETE" }))),

  // Everything the viewer and side panel need for one scan. Parts an older session lacks (404) come back null;
  // parts that should be there but could not be loaded are named in `failed`.
  async session(id: string, signal?: AbortSignal) {
    const failed: string[] = [];
    const part = <T>(name: string) =>
      getJSON<T>(`/api/sessions/${id}/${name}`, signal).catch((e: unknown) => {
        if (!(e instanceof HttpError && e.status === 404)) failed.push(name);
        return null;
      });
    const [organs, report, status, findings] = await Promise.all([
      part<Organs>("organs"),
      part<Report>("report"),
      getJSON<Status>(`/api/sessions/${id}/status`, signal),
      part<Findings>("findings"),
    ]);
    // older sessions have no findings: then the viewer shows organs only
    const usable = status.has_seg && status.has_findings && findings && findings.cards ? findings : null;
    return { organs: organs || {}, report, status, findings: usable, failed };
  },

  async chat(id: string, question: string, activeRegion: string | null): Promise<ChatTurn> {
    const r = await fetch(`/api/sessions/${id}/chat`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question, active_region: activeRegion }),
    });
    return readJSON<ChatTurn>(r);
  },

  // Push-to-talk: MedGemma 2 hears the recorded question (16 kHz WAV) on this Mac.
  async transcribe(wav: Blob): Promise<{ text: string; audio_s: number; stats?: { stt_s?: number } }> {
    const form = new FormData();
    form.append("audio", wav, "question.wav");
    return readJSON(await fetch("/api/transcribe", { method: "POST", body: form }));
  },

  start: async (req: () => Promise<Response>) => readJSON<Started>(await req()),
  upload: (ct: File, report: File) => {
    const form = new FormData();
    form.append("ct", ct);
    form.append("report", report);
    return api.start(() => fetch("/api/sessions", { method: "POST", body: form }));
  },
  // The demo always processes AMOS 0155 from scratch (the server deletes its earlier session first).
  demo: () => api.start(() => fetch("/api/demo/amos_0155/process", { method: "POST" })),
};
