// "Organ Ninja": cute organs float up; swipe a scanner beam through them to scan them.
// A scanned organ smiles, sparkles and shows one short true fact. Poop emojis
// float up too: swiping one only resets the combo. Nothing is cut or hurt.
// Plays itself (it swipes the organs and avoids the poops); a press-and-drag hands control
// to the user, and after a while without input it goes back to playing itself.
// Pure logic (no canvas), so `npm test` can check it.
import { ORGANS, type OrganDef } from "./game.ts";

export type Thing = {
  id: number;
  organ: OrganDef | null; // null: a poop emoji to avoid
  x: number;
  y: number;
  vx: number;
  vy: number;
  rot: number;
  vr: number;
  r: number; // hit radius, px
  scanned: number; // seconds since scanned; -1 = not yet
};
export type Pt = { x: number; y: number; t: number };
export type Fact = { organ: OrganDef; x: number; y: number; t: number };
export type Spark = { x: number; y: number; vx: number; vy: number; t: number; colour: string };
export type Popup = { x: number; y: number; t: number; text: string; good: boolean };

export type NinjaState = {
  w: number;
  h: number;
  things: Thing[];
  trail: Pt[];
  mode: "demo" | "player";
  down: boolean; // player is pressing
  score: number;
  best: number;
  combo: number; // organs in the current swipe
  streak: number;
  idle: number;
  spawnIn: number;
  clock: number;
  nextId: number;
  facts: Fact[];
  sparks: Spark[];
  popups: Popup[];
  ai: { id: number; from: [number, number]; to: [number, number]; t: number; dur: number } | null;
  aiWait: number;
  lastFact: string;
};

export const IDLE_TO_DEMO = 10; // seconds
export const CLOUD_SHARE = 0.18;
const TRAIL_LIFE = 0.16; // seconds a beam point stays

export const gravity = (s: { h: number }) => s.h * 1.25; // px/s²

export function newNinja(w: number, h: number): NinjaState {
  return {
    w, h, things: [], trail: [], mode: "demo", down: false, score: 0, best: 0, combo: 0, streak: 0,
    idle: 0, spawnIn: 0.3, clock: 0, nextId: 1, facts: [], sparks: [], popups: [], ai: null, aiWait: 0.6, lastFact: "",
  };
}

export function resizeNinja(s: NinjaState, w: number, h: number) {
  const fx = w / s.w, fy = h / s.h;
  for (const t of s.things) { t.x *= fx; t.y *= fy; t.vy *= fy; t.vx *= fx; }
  s.w = w;
  s.h = h;
}

// Distance from point (px, py) to segment a-b.
export function segDist(ax: number, ay: number, bx: number, by: number, px: number, py: number) {
  const dx = bx - ax, dy = by - ay;
  const L = dx * dx + dy * dy;
  const k = L ? Math.max(0, Math.min(1, ((px - ax) * dx + (py - ay) * dy) / L)) : 0;
  return Math.hypot(ax + k * dx - px, ay + k * dy - py);
}

function launch(s: NinjaState, rand: () => number) {
  const cloud = rand() < CLOUD_SHARE;
  const size = Math.max(30, Math.min(56, Math.min(s.w, s.h) / 9.5));
  const x = s.w * (0.15 + rand() * 0.7);
  const apex = s.h * (0.16 + rand() * 0.26); // highest point, from the top
  const g = gravity(s);
  const vy = -Math.sqrt(2 * g * (s.h + size - apex));
  const vx = ((s.w / 2 - x) / s.w) * (120 + rand() * 120);
  s.things.push({
    id: s.nextId++, organ: cloud ? null : ORGANS[Math.floor(rand() * ORGANS.length)],
    x, y: s.h + size, vx, vy, rot: (rand() - 0.5) * 0.6, vr: (rand() - 0.5) * 1.6, r: size * 0.9, scanned: -1,
  });
}

// The beam moved from a to b: scan what it touches.
function sweep(s: NinjaState, a: Pt, b: Pt) {
  for (const t of s.things) {
    if (t.scanned >= 0) continue;
    if (segDist(a.x, a.y, b.x, b.y, t.x, t.y) > t.r) continue;
    t.scanned = 0;
    if (t.organ) {
      s.combo += 1;
      s.streak += 1;
      s.score += s.combo >= 2 ? 2 : 1;
      s.best = Math.max(s.best, s.score);
      s.popups.push({ x: t.x, y: t.y - t.r, t: 0, text: s.combo >= 2 ? `combo ×${s.combo}` : "+1", good: true });
      // show a fact, not the same one twice in a row
      if (t.organ.name !== s.lastFact) {
        s.facts = [...s.facts.slice(-1), { organ: t.organ, x: t.x, y: t.y - t.r - 10, t: 0 }];
        s.lastFact = t.organ.name;
      }
      for (let i = 0; i < 14; i++) {
        const a2 = (i / 14) * Math.PI * 2;
        s.sparks.push({ x: t.x, y: t.y, vx: Math.cos(a2) * 160, vy: Math.sin(a2) * 160 - 60, t: 0, colour: i % 2 ? "#ffffff" : t.organ.colour });
      }
    } else {
      s.combo = 0;
      s.streak = 0;
      s.popups.push({ x: t.x, y: t.y - t.r, t: 0, text: "ew! 💩", good: false });
    }
  }
}

function addPoint(s: NinjaState, x: number, y: number) {
  const p = { x, y, t: s.clock };
  const last = s.trail[s.trail.length - 1];
  s.trail.push(p);
  if (last && s.clock - last.t < TRAIL_LIFE) sweep(s, last, p);
}

// Player input: press, drag, release.
export function pointerDown(s: NinjaState, x: number, y: number) {
  if (s.mode === "demo") {
    s.mode = "player";
    s.score = 0;
    s.streak = 0;
    s.trail = [];
    s.ai = null;
  }
  s.down = true;
  s.idle = 0;
  s.combo = 0;
  s.trail.push({ x, y, t: s.clock });
}
export function pointerMove(s: NinjaState, x: number, y: number) {
  if (s.mode !== "player" || !s.down) return;
  s.idle = 0;
  addPoint(s, x, y);
}
export function pointerUp(s: NinjaState) {
  s.down = false;
  s.combo = 0;
}

// Demo: pick an organ near the top of its arc and plan a swipe through it that misses every cloud.
function planSwipe(s: NinjaState, rand: () => number) {
  const targets = s.things.filter((t) => t.organ && t.scanned < 0 && t.vy > -s.h * 0.5 && t.y < s.h * 0.75 && t.y > 0);
  if (!targets.length) return;
  const t = targets[Math.floor(rand() * targets.length)];
  const clouds = s.things.filter((c) => !c.organ && c.scanned < 0);
  const len = t.r * 3.2;
  for (const ang of [-0.5, 0.4, -1.2, 1.1, 0]) {
    const a = ang + (rand() - 0.5) * 0.2;
    const dx = Math.cos(a) * len, dy = Math.sin(a) * len;
    const dur = 0.16;
    // where everything will be while the swipe runs (clouds move too)
    const safe = clouds.every((c) => {
      for (let k = 0; k <= 4; k++) {
        const tt = (k / 4) * dur;
        const cx = c.x + c.vx * tt, cy = c.y + c.vy * tt + 0.5 * gravity(s) * tt * tt;
        const ox = t.vx * tt, oy = t.vy * tt + 0.5 * gravity(s) * tt * tt;
        if (segDist(t.x + ox - dx / 2, t.y + oy - dy / 2, t.x + ox + dx / 2, t.y + oy + dy / 2, cx, cy) < c.r + 14) return false;
      }
      return true;
    });
    if (safe) {
      s.ai = { id: t.id, from: [t.x - dx / 2, t.y - dy / 2], to: [t.x + dx / 2, t.y + dy / 2], t: 0, dur };
      s.trail = [];
      s.combo = 0;
      return;
    }
  }
}

// Advance by dt seconds.
export function stepNinja(s: NinjaState, dt: number, rand: () => number = Math.random) {
  dt = Math.min(dt, 0.05);
  s.clock += dt;
  const g = gravity(s);

  if (s.mode === "player") {
    s.idle += dt;
    if (s.idle > IDLE_TO_DEMO && !s.down) s.mode = "demo";
  }

  s.spawnIn -= dt;
  if (s.spawnIn <= 0) {
    const n = rand() < 0.3 ? 2 : 1;
    for (let i = 0; i < n; i++) launch(s, rand);
    s.spawnIn = 0.9 + rand() * 0.7;
  }

  for (const t of s.things) {
    if (t.scanned >= 0) {
      t.scanned += dt; // scanned things float up softly and fade
      t.vy = Math.min(t.vy, -40);
      t.y += t.vy * dt * 0.3;
      t.x += t.vx * dt * 0.3;
      continue;
    }
    t.vy += g * dt;
    t.x += t.vx * dt;
    t.y += t.vy * dt;
    t.rot += t.vr * dt;
  }
  // gone: below the field after the arc, or faded after the scan
  for (const t of s.things) {
    if (t.organ && t.scanned < 0 && t.vy > 0 && t.y > s.h + t.r * 2) s.streak = 0; // missed: only the streak ends
  }
  s.things = s.things.filter((t) => (t.scanned >= 0 ? t.scanned < 1.1 : !(t.vy > 0 && t.y > s.h + t.r * 2)));

  if (s.mode === "demo") {
    if (s.ai) {
      // the planned swipe follows its organ as it moves
      const target = s.things.find((x) => x.id === s.ai!.id);
      const k = Math.min(1, (s.ai.t += dt) / s.ai.dur);
      if (target) {
        const cx = (s.ai.from[0] + s.ai.to[0]) / 2, cy = (s.ai.from[1] + s.ai.to[1]) / 2;
        const ox = target.scanned < 0 ? target.x - cx : 0, oy = target.scanned < 0 ? target.y - cy : 0;
        s.ai.from = [s.ai.from[0] + ox, s.ai.from[1] + oy];
        s.ai.to = [s.ai.to[0] + ox, s.ai.to[1] + oy];
      }
      const e = 1 - (1 - k) * (1 - k);
      addPoint(s, s.ai.from[0] + (s.ai.to[0] - s.ai.from[0]) * e, s.ai.from[1] + (s.ai.to[1] - s.ai.from[1]) * e);
      if (k >= 1) {
        s.ai = null;
        s.aiWait = 0.35 + rand() * 0.5;
      }
    } else if ((s.aiWait -= dt) <= 0) {
      planSwipe(s, rand);
    }
  }

  s.trail = s.trail.filter((p) => s.clock - p.t < TRAIL_LIFE);
  for (const sp of s.sparks) {
    sp.t += dt;
    sp.x += sp.vx * dt;
    sp.y += sp.vy * dt;
    sp.vy += g * 0.4 * dt;
  }
  s.sparks = s.sparks.filter((sp) => sp.t < 0.7);
  s.popups = s.popups.filter((p) => (p.t += dt) < 0.9);
  s.facts = s.facts.filter((f) => (f.t += dt) < 3.2);
}
