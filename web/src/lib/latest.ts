// Opening scans one at a time. A newer request makes the older one stale: its signal is aborted, it never
// runs if it was still waiting, and a running one must check the signal before it changes anything on screen.

export function latestOnly<T, R>(run: (arg: T, signal: AbortSignal) => Promise<R>) {
  let current: AbortController | null = null;
  let last: Promise<unknown> = Promise.resolve();

  const cancel = () => {
    current?.abort();
    current = null;
  };

  /** The result of `run`, or null if a newer request (or cancel) came first. */
  const request = (arg: T): Promise<R | null> => {
    cancel();
    const mine = new AbortController();
    current = mine;
    const job = last.then(async () => {
      if (mine.signal.aborted) return null;
      const result = await run(arg, mine.signal);
      return mine.signal.aborted ? null : result;
    });
    last = job.catch(() => {}); // a failed scan must not block the next one
    return job;
  };

  return { request, cancel };
}
