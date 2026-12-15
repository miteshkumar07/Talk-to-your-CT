// When the processing screen moves on to the other game.
// Every 30 s, but never while someone is playing: it waits until they have left
// the game alone for 10 s (the same time the games take to go back to autoplay).
export const ROTATE_MS = 30_000;
export const PLAYING_MS = 10_000;

export function shouldRotate(now: number, since: number, lastInput: number): boolean {
  return now - since >= ROTATE_MS && now - lastInput >= PLAYING_MS;
}

export function rotateProgress(now: number, since: number): number {
  return Math.max(0, Math.min(1, (now - since) / ROTATE_MS));
}
