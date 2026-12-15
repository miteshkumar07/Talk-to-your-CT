// Light / dark theme. Dark is the default; the choice is remembered on this computer (localStorage).
export type Theme = "dark" | "light";
const KEY = "ttyct.theme";

export const savedTheme = (): Theme => (localStorage.getItem(KEY) === "light" ? "light" : "dark");

export function applyTheme(t: Theme) {
  document.documentElement.dataset.theme = t;
  localStorage.setItem(KEY, t);
}

// Colours for the game canvases (Organ Ninja, Organ Sort), read each frame so the switch applies at once.
const DARK = {
  accent: "#7de2b8", accentRgb: "125,226,184", beamRgb: "169,240,208", miss: "#f08a7a",
  dots: "rgba(255,255,255,0.045)", guide: "rgba(255,255,255,0.05)", binLine: "rgba(255,255,255,0.09)",
  binText: "rgba(236,234,228,0.72)", soft: "#b9b7b0",
  tagBg: "rgba(10,11,12,0.75)", tagText: "#eceae4", cardBg: "rgba(20,21,24,0.92)", cardText: "#d9d7d0",
};
export type GameColours = typeof DARK;
const LIGHT: GameColours = {
  accent: "#0e9a6c", accentRgb: "14,154,108", beamRgb: "14,154,108", miss: "#c8412f",
  dots: "rgba(10,30,22,0.09)", guide: "rgba(10,30,22,0.08)", binLine: "rgba(10,30,22,0.13)",
  binText: "rgba(18,24,22,0.72)", soft: "#6a7572",
  tagBg: "rgba(255,255,255,0.92)", tagText: "#121816", cardBg: "rgba(255,255,255,0.96)", cardText: "#3b4542",
};
export const gameColours = (t: Theme = currentTheme()): GameColours => (t === "light" ? LIGHT : DARK);
const currentTheme = (): Theme =>
  typeof document !== "undefined" && document.documentElement.dataset.theme === "light" ? "light" : "dark";
