// Small checks on text that comes from outside: the address bar, the question box, the server's error answers.

/** The scan id in the address (#amos_0144); "" if there is none or the address is malformed (#%E0%A4%A). */
export function scanFromHash(hash: string): string {
  try {
    return decodeURIComponent(hash.replace(/^#/, ""));
  } catch {
    return "";
  }
}

export const MAX_QUESTION = 1000; // same limit as ChatRequest in backend/app/main.py

/** What to tell the user about a question that is too long, or null. */
export function questionProblem(text: string): string | null {
  const n = text.trim().length;
  return n > MAX_QUESTION ? `Your question is too long (${n} characters). Please shorten it to ${MAX_QUESTION} characters or fewer.` : null;
}

/** An error answer from the server. `detail` is its own explanation, when it gave a readable one. */
export class HttpError extends Error {
  status: number;
  detail: string | null;
  constructor(status: number, body: unknown) {
    const d = (body as { detail?: unknown } | null)?.detail; // a list (not text) when FastAPI rejects the input
    const detail = typeof d === "string" && d.trim() ? d.trim() : null;
    super(detail || `HTTP ${status}`);
    this.status = status;
    this.detail = detail;
  }
}

/** The line shown in the chat when no answer came back. */
export function chatErrorText(e: unknown): string {
  if (e instanceof HttpError && e.detail) return e.detail;
  return `The answer could not be made (${(e as Error).message}). Please try again.`;
}
