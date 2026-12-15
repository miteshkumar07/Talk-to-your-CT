// "Organ Sort": an organ drifts down; steer it into the body region it belongs to.
// It plays itself while a scan is processing; a click hands control to the user,
// and after a while without input it goes back to playing itself.
// Pure logic (no canvas), so `npm test` can check it.

export type Region = "Chest" | "Abdomen" | "Pelvis";
export const REGIONS: Region[] = ["Chest", "Abdomen", "Pelvis"];

export type Shape = "lung" | "heart" | "liver" | "bean" | "stomach" | "drop" | "tube" | "blob" | "gland";

export type OrganDef = { name: string; region: Region; shape: Shape; colour: string; fact: string };

// Plain anatomy: which body region each organ sits in, and one short true fact (shown in Organ Ninja).
export const ORGANS: OrganDef[] = [
  { name: "Lung", region: "Chest", shape: "lung", colour: "#e5867b", fact: "Brings oxygen into your blood. You breathe about 20,000 times a day." },
  { name: "Heart", region: "Chest", shape: "heart", colour: "#e0647a", fact: "Pumps blood around your body, about 100,000 beats a day." },
  { name: "Oesophagus", region: "Chest", shape: "tube", colour: "#d8a274", fact: "The food pipe: carries each bite from your mouth to your stomach." },
  { name: "Thymus", region: "Chest", shape: "gland", colour: "#c7a6dc", fact: "Trains immune cells, mostly in childhood, then slowly shrinks." },
  { name: "Liver", region: "Abdomen", shape: "liver", colour: "#c07a5a", fact: "Cleans your blood and stores energy. It can regrow lost tissue." },
  { name: "Stomach", region: "Abdomen", shape: "stomach", colour: "#e2b272", fact: "Mixes food with acid and starts digesting it." },
  { name: "Kidney", region: "Abdomen", shape: "bean", colour: "#b86d7c", fact: "Filters your blood and makes urine. Most people have two." },
  { name: "Spleen", region: "Abdomen", shape: "bean", colour: "#a07ad0", fact: "Filters old blood cells and helps fight infections." },
  { name: "Pancreas", region: "Abdomen", shape: "gland", colour: "#e6c47a", fact: "Makes insulin and the juices that digest food." },
  { name: "Gallbladder", region: "Abdomen", shape: "drop", colour: "#7cc496", fact: "Stores bile, which helps you digest fat." },
  { name: "Bladder", region: "Pelvis", shape: "drop", colour: "#e3cf86", fact: "Stores urine and stretches as it fills." },
  { name: "Rectum", region: "Pelvis", shape: "tube", colour: "#cf8a6a", fact: "The last part of the bowel, just before the exit." },
  { name: "Prostate", region: "Pelvis", shape: "blob", colour: "#8fb0e0", fact: "A small gland below the bladder in men." },
  { name: "Uterus", region: "Pelvis", shape: "blob", colour: "#e398b8", fact: "The womb, where a baby grows during pregnancy." },
];

export type Piece = { organ: OrganDef; x: number; y: number; vx: number; spin: number };
export type Burst = { x: number; y: number; t: number; ok: boolean; colour: string; text: string };

export type GameState = {
  w: number;
  h: number;
  piece: Piece;
  target: number; // where the piece is steered to (x, px)
  mode: "demo" | "player";
  score: number;
  streak: number;
  best: number;
  speed: number; // fall speed, px/s
  idle: number; // seconds without player input
  think: number; // demo: seconds before it starts steering
  bursts: Burst[];
  glow: number[]; // per region bin: 1 just after a catch, fades to 0
  shake: number;
};

export const BIN_HEIGHT = 0.2; // bins take the lowest 20% of the field
export const IDLE_TO_DEMO = 10; // seconds

export const laneCentre = (s: { w: number }, i: number) => (s.w * (i + 0.5)) / REGIONS.length;
export const laneAt = (s: { w: number }, x: number) => Math.min(REGIONS.length - 1, Math.max(0, Math.floor((x / s.w) * REGIONS.length)));

function pick(rand: () => number): OrganDef {
  // region first, so Pelvis comes as often as the longer Abdomen list
  const region = REGIONS[Math.floor(rand() * REGIONS.length)];
  const list = ORGANS.filter((o) => o.region === region);
  return list[Math.floor(rand() * list.length)];
}

function spawn(s: { w: number; h: number }, rand: () => number): Piece {
  return { organ: pick(rand), x: s.w * (0.2 + rand() * 0.6), y: -s.h * 0.08, vx: 0, spin: (rand() - 0.5) * 0.6 };
}

export function newGame(w: number, h: number, rand: () => number = Math.random): GameState {
  return {
    w, h, piece: spawn({ w, h }, rand), target: w / 2, mode: "demo",
    score: 0, streak: 0, best: 0, speed: 120, idle: 0, think: 0.35,
    bursts: [], glow: [0, 0, 0], shake: 0,
  };
}

export function resize(s: GameState, w: number, h: number) {
  const fx = w / s.w;
  s.piece.x *= fx;
  s.target *= fx;
  s.piece.y *= h / s.h;
  s.w = w;
  s.h = h;
}

// The player moved the pointer or pressed a key: they take over, score starts fresh.
export function playerInput(s: GameState, x: number) {
  if (s.mode === "demo") {
    s.mode = "player";
    s.score = 0;
    s.streak = 0;
    s.speed = 120;
  }
  s.idle = 0;
  s.target = Math.min(s.w - 1, Math.max(1, x));
}

export function nudge(s: GameState, lanes: number) {
  const lane = laneAt(s, s.target) + lanes;
  playerInput(s, laneCentre(s, Math.min(REGIONS.length - 1, Math.max(0, lane))));
}

// Advance the game by dt seconds. Returns "hit" / "miss" when a piece lands, else null.
export function step(s: GameState, dt: number, rand: () => number = Math.random): "hit" | "miss" | null {
  dt = Math.min(dt, 0.05); // after a hidden tab or a slow frame, do not jump
  if (s.mode === "player") {
    s.idle += dt;
    if (s.idle > IDLE_TO_DEMO) s.mode = "demo";
  }
  if (s.mode === "demo") {
    s.think -= dt;
    if (s.think <= 0) s.target = laneCentre(s, REGIONS.indexOf(s.piece.organ.region));
  }
  // springy steering: smooth, a little overshoot, feels alive
  const p = s.piece;
  p.vx += (s.target - p.x) * 38 * dt;
  p.vx *= Math.exp(-9 * dt);
  p.x += p.vx * dt;
  p.y += s.speed * dt;
  s.glow = s.glow.map((g) => Math.max(0, g - dt * 1.8));
  s.shake = Math.max(0, s.shake - dt * 3);
  s.bursts = s.bursts.filter((b) => (b.t += dt) < 1.1);

  if (p.y < s.h * (1 - BIN_HEIGHT)) return null;
  const lane = laneAt(s, p.x);
  const ok = REGIONS[lane] === p.organ.region;
  s.bursts.push({ x: p.x, y: s.h * (1 - BIN_HEIGHT), t: 0, ok, colour: p.organ.colour, text: ok ? "+1" : `${p.organ.name} → ${p.organ.region}` });
  if (ok) {
    s.score += 1;
    s.streak += 1;
    s.best = Math.max(s.best, s.score);
    s.glow[lane] = 1;
    s.speed = Math.min(260, s.speed + 6);
  } else {
    s.streak = 0;
    s.shake = 1;
    s.speed = Math.max(120, s.speed - 20);
  }
  s.piece = spawn(s, rand);
  s.think = 0.25 + rand() * 0.35;
  if (s.mode === "player") s.target = s.piece.x;
  return ok ? "hit" : "miss";
}
