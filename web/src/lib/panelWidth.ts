// Width of the chat panel (right side), changed by dragging the handle between viewer and chat.
// Remembered on this computer; null means the default CSS width.
const KEY = "ttyct.chatWidth";
export const MIN_CHAT = 320;
export const MIN_VIEWER = 420; // the CT viewer always keeps at least this much

export function clampChat(w: number, windowW: number): number {
  const max = Math.max(MIN_CHAT, Math.min(windowW * 0.7, windowW - MIN_VIEWER));
  return Math.round(Math.min(max, Math.max(MIN_CHAT, w)));
}

export function savedChatWidth(): number | null {
  const n = Number(localStorage.getItem(KEY));
  return Number.isFinite(n) && n > 0 ? n : null;
}

export function saveChatWidth(w: number | null) {
  if (w === null) localStorage.removeItem(KEY);
  else localStorage.setItem(KEY, String(w));
}
