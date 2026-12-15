// Organ drawings shared by the games: simple shapes with a cute face (eyes, cheeks, smile).
// Canvas 2D only; shapes are drawn in unit coordinates (about -1..1) and scaled by the caller.
import { gameColours } from "./theme.ts";
import type { OrganDef, Shape } from "./game.ts";

export function shapePath(ctx: CanvasRenderingContext2D, shape: Shape) {
  ctx.beginPath();
  switch (shape) {
    case "lung":
      ctx.moveTo(0.15, -0.95);
      ctx.bezierCurveTo(0.75, -0.8, 0.85, 0.5, 0.65, 0.92);
      ctx.bezierCurveTo(0.3, 1.02, -0.4, 0.95, -0.55, 0.7);
      ctx.bezierCurveTo(-0.7, 0.2, -0.45, -0.85, 0.15, -0.95);
      break;
    case "heart":
      ctx.moveTo(0, 0.85);
      ctx.bezierCurveTo(-0.95, 0.15, -0.8, -0.85, 0, -0.35);
      ctx.bezierCurveTo(0.8, -0.85, 0.95, 0.15, 0, 0.85);
      break;
    case "liver":
      ctx.moveTo(-1, -0.35);
      ctx.bezierCurveTo(-0.6, -0.8, 0.6, -0.75, 1, -0.45);
      ctx.bezierCurveTo(0.7, 0.05, 0.1, 0.6, -0.55, 0.62);
      ctx.bezierCurveTo(-0.95, 0.55, -1.1, 0.05, -1, -0.35);
      break;
    case "bean":
      ctx.moveTo(0, -0.95);
      ctx.bezierCurveTo(0.75, -0.95, 0.75, 0.95, 0, 0.95);
      ctx.bezierCurveTo(-0.5, 0.95, -0.55, 0.45, -0.25, 0.2);
      ctx.bezierCurveTo(-0.1, 0.05, -0.1, -0.05, -0.25, -0.2);
      ctx.bezierCurveTo(-0.55, -0.45, -0.5, -0.95, 0, -0.95);
      break;
    case "stomach":
      ctx.moveTo(-0.35, -0.95);
      ctx.bezierCurveTo(-0.1, -0.95, 0.05, -0.6, 0.35, -0.55);
      ctx.bezierCurveTo(0.95, -0.4, 0.95, 0.75, 0.2, 0.85);
      ctx.bezierCurveTo(-0.3, 0.9, -0.7, 0.75, -0.95, 0.55);
      ctx.lineTo(-0.85, 0.3);
      ctx.bezierCurveTo(-0.55, 0.45, -0.15, 0.5, 0.05, 0.3);
      ctx.bezierCurveTo(0.25, 0.05, -0.05, -0.2, -0.3, -0.45);
      ctx.closePath();
      break;
    case "drop":
      ctx.moveTo(0, -0.95);
      ctx.bezierCurveTo(0.45, -0.4, 0.8, 0.05, 0.8, 0.35);
      ctx.bezierCurveTo(0.8, 0.8, 0.4, 0.95, 0, 0.95);
      ctx.bezierCurveTo(-0.4, 0.95, -0.8, 0.8, -0.8, 0.35);
      ctx.bezierCurveTo(-0.8, 0.05, -0.45, -0.4, 0, -0.95);
      break;
    case "tube":
      ctx.moveTo(-0.22, -0.95);
      ctx.bezierCurveTo(-0.3, -0.3, 0.35, 0.1, 0.15, 0.95);
      ctx.lineTo(0.48, 0.95);
      ctx.bezierCurveTo(0.68, 0.05, 0.05, -0.35, 0.18, -0.95);
      ctx.closePath();
      break;
    case "gland":
      ctx.moveTo(-1, 0.1);
      ctx.bezierCurveTo(-0.9, -0.4, -0.4, -0.35, 0.1, -0.2);
      ctx.bezierCurveTo(0.6, -0.05, 1, -0.25, 1, 0.05);
      ctx.bezierCurveTo(1, 0.3, 0.5, 0.3, 0.1, 0.25);
      ctx.bezierCurveTo(-0.4, 0.2, -0.75, 0.55, -1, 0.1);
      break;
    default:
      ctx.ellipse(0, 0, 0.75, 0.62, 0, 0, Math.PI * 2);
  }
}

// Where the face sits on each shape (unit coordinates) and how big it is.
const FACE: Record<Shape, { x: number; y: number; spread: number; s: number }> = {
  lung: { x: 0.05, y: 0.1, spread: 0.22, s: 1 },
  heart: { x: 0, y: 0.02, spread: 0.24, s: 1 },
  liver: { x: -0.25, y: 0.0, spread: 0.24, s: 1 },
  bean: { x: 0.25, y: 0, spread: 0.17, s: 0.85 },
  stomach: { x: 0.38, y: 0.3, spread: 0.19, s: 0.85 },
  drop: { x: 0, y: 0.42, spread: 0.23, s: 1 },
  tube: { x: 0.24, y: 0.12, spread: 0.1, s: 0.6 },
  gland: { x: -0.15, y: 0.03, spread: 0.17, s: 0.6 },
  blob: { x: 0, y: 0, spread: 0.24, s: 1 },
};

export type Mood = "calm" | "happy";

// One organ at (x, y): body, soft glow, shine, face. blink 0..1 closes the eyes.
export function drawOrgan(ctx: CanvasRenderingContext2D, organ: OrganDef, x: number, y: number, size: number, rot: number,
  mood: Mood = "calm", blink = 0, alpha = 1) {
  ctx.save();
  ctx.globalAlpha *= alpha;
  ctx.translate(x, y);
  ctx.rotate(rot);
  ctx.scale(size, size);
  ctx.shadowColor = organ.colour;
  ctx.shadowBlur = mood === "happy" ? 34 : 20;
  shapePath(ctx, organ.shape);
  ctx.fillStyle = organ.colour;
  ctx.fill();
  ctx.shadowBlur = 0;
  ctx.lineWidth = 0.05;
  ctx.strokeStyle = "rgba(255,255,255,0.4)";
  ctx.stroke();
  ctx.save();
  ctx.clip();
  ctx.fillStyle = "rgba(255,255,255,0.24)";
  ctx.beginPath();
  ctx.ellipse(-0.25, -0.5, 0.55, 0.3, -0.5, 0, Math.PI * 2);
  ctx.fill();
  ctx.restore();

  const f = FACE[organ.shape];
  ctx.translate(f.x, f.y);
  ctx.scale(f.s, f.s);
  const ink = "#2a1b1f";
  // cheeks
  ctx.fillStyle = "rgba(255,140,160,0.55)";
  for (const side of [-1, 1]) {
    ctx.beginPath();
    ctx.ellipse(side * (f.spread / f.s + 0.13), 0.16, 0.1, 0.06, 0, 0, Math.PI * 2);
    ctx.fill();
  }
  // eyes
  ctx.fillStyle = ink;
  ctx.strokeStyle = ink;
  ctx.lineWidth = 0.055;
  ctx.lineCap = "round";
  for (const side of [-1, 1]) {
    const ex = side * (f.spread / f.s);
    if (mood === "happy") {
      ctx.beginPath(); // ^ ^ eyes
      ctx.arc(ex, 0.02, 0.08, Math.PI * 1.1, Math.PI * 1.9);
      ctx.stroke();
    } else {
      ctx.beginPath();
      ctx.ellipse(ex, 0, 0.075, 0.09 * Math.max(0.12, 1 - blink), 0, 0, Math.PI * 2);
      ctx.fill();
      ctx.fillStyle = "rgba(255,255,255,0.9)"; // eye sparkle
      ctx.beginPath();
      ctx.arc(ex + 0.025, -0.03, 0.025 * (1 - blink), 0, Math.PI * 2);
      ctx.fill();
      ctx.fillStyle = ink;
    }
  }
  // smile
  ctx.beginPath();
  if (mood === "happy") {
    ctx.arc(0, 0.12, 0.11, 0.1 * Math.PI, 0.9 * Math.PI);
    ctx.closePath();
    ctx.fillStyle = "#7a2f3d";
    ctx.fill();
  } else {
    ctx.arc(0, 0.1, 0.07, 0.15 * Math.PI, 0.85 * Math.PI);
    ctx.stroke();
  }
  ctx.restore();
}

// The thing to avoid: a poop emoji (drawn with the Mac's own emoji font, nothing is downloaded).
// Swiping one only resets the combo; it then shakes and greys out.
export function drawArtefact(ctx: CanvasRenderingContext2D, x: number, y: number, size: number, rot: number, t: number, zapped = 0) {
  ctx.save();
  ctx.translate(x + (zapped ? Math.sin(t * 70) * 3 * zapped : 0), y);
  ctx.rotate(rot * 0.3);
  ctx.font = `${Math.round(size * 1.9)}px "Apple Color Emoji", "Segoe UI Emoji", "Noto Color Emoji", sans-serif`;
  ctx.textAlign = "center";
  ctx.textBaseline = "middle";
  if (zapped) {
    ctx.filter = "grayscale(1)";
    ctx.globalAlpha = 0.75;
  }
  ctx.fillStyle = "#000"; // opaque: an emoji takes the alpha of the current fill colour
  ctx.fillText("💩", 0, size * 0.08);
  ctx.restore();
}

// Rounded fact card with wrapped text, centred on x, above y.
export function drawFactCard(ctx: CanvasRenderingContext2D, x: number, y: number, title: string, text: string, colour: string,
  alpha: number, maxW: number) {
  ctx.save();
  ctx.globalAlpha *= alpha;
  ctx.font = `400 13px "Geist Variable", system-ui, sans-serif`;
  const words = text.split(" ");
  const lines: string[] = [];
  let line = "";
  for (const w of words) {
    const test = line ? `${line} ${w}` : w;
    if (ctx.measureText(test).width > maxW - 28 && line) {
      lines.push(line);
      line = w;
    } else line = test;
  }
  if (line) lines.push(line);
  const width = Math.min(maxW, Math.max(...lines.map((l) => ctx.measureText(l).width)) + 28);
  const h = 40 + lines.length * 18;
  const left = Math.max(8, Math.min(ctx.canvas.clientWidth - width - 8, x - width / 2));
  const top = Math.max(8, y - h);
  ctx.beginPath();
  ctx.roundRect(left, top, width, h, 12);
  const c = gameColours();
  ctx.fillStyle = c.cardBg;
  ctx.fill();
  ctx.strokeStyle = colour;
  ctx.lineWidth = 1;
  ctx.stroke();
  ctx.fillStyle = colour;
  ctx.font = `400 19px "Instrument Serif", serif`;
  ctx.textAlign = "left";
  ctx.textBaseline = "top";
  ctx.fillText(title, left + 14, top + 10);
  ctx.fillStyle = c.cardText;
  ctx.font = `400 13px "Geist Variable", system-ui, sans-serif`;
  lines.forEach((l, i) => ctx.fillText(l, left + 14, top + 34 + i * 18));
  ctx.restore();
}
