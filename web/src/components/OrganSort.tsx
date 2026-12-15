// Canvas view of the Organ Sort game (rules in lib/game.ts).
// Plays itself; a click, the mouse or the arrow keys take over. Light on the CPU: one canvas,
// requestAnimationFrame (paused by the browser in hidden tabs), pixel ratio capped at 2.
import { useEffect, useRef, type PointerEvent } from "react";
import { BIN_HEIGHT, REGIONS, laneCentre, newGame, nudge, playerInput, resize, step, type GameState } from "../lib/game.ts";
import { drawOrgan } from "../lib/organArt.ts";
import { gameColours } from "../lib/theme.ts";

function roundRect(ctx: CanvasRenderingContext2D, x: number, y: number, w: number, h: number, r: number) {
  ctx.beginPath();
  ctx.roundRect(x, y, w, h, r);
}

function draw(ctx: CanvasRenderingContext2D, g: GameState, t: number) {
  const { w, h } = g;
  const c = gameColours();
  const MINT = c.accent, MISS = c.miss;
  ctx.clearRect(0, 0, w, h);
  const shakeX = g.shake ? Math.sin(t * 60) * 5 * g.shake : 0;
  ctx.save();
  ctx.translate(shakeX, 0);

  // scan-bed dot grid
  ctx.fillStyle = c.dots;
  const gap = 26;
  for (let y = gap / 2; y < h * (1 - BIN_HEIGHT); y += gap) for (let x = gap / 2; x < w; x += gap) ctx.fillRect(x, y, 1.2, 1.2);

  // lane guides
  ctx.strokeStyle = c.guide;
  ctx.setLineDash([3, 7]);
  for (let i = 1; i < REGIONS.length; i++) {
    const x = (w * i) / REGIONS.length;
    ctx.beginPath();
    ctx.moveTo(x, 0);
    ctx.lineTo(x, h * (1 - BIN_HEIGHT));
    ctx.stroke();
  }
  ctx.setLineDash([]);

  // bins
  const binTop = h * (1 - BIN_HEIGHT);
  const bw = w / REGIONS.length;
  REGIONS.forEach((r, i) => {
    const x = i * bw + 8, y = binTop + 6, ww = bw - 16, hh = h * BIN_HEIGHT - 14;
    const glow = g.glow[i];
    roundRect(ctx, x, y, ww, hh, 14);
    ctx.fillStyle = `rgba(${c.accentRgb},${0.04 + glow * 0.18})`;
    ctx.fill();
    ctx.strokeStyle = glow ? `rgba(${c.accentRgb},${0.25 + glow * 0.6})` : c.binLine;
    ctx.lineWidth = 1;
    ctx.stroke();
    ctx.fillStyle = glow ? MINT : c.binText;
    ctx.font = `400 ${Math.max(18, Math.min(30, bw / 7))}px "Instrument Serif", serif`;
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillText(r, x + ww / 2, y + hh / 2);
  });

  // falling organ
  const p = g.piece;
  const size = Math.max(26, Math.min(48, Math.min(w, h) / 11));
  const tilt = Math.max(-0.5, Math.min(0.5, p.vx / 900)) + p.spin * 0.2;
  // target hint in the demo: faint column over the right bin
  if (g.mode === "demo" && g.think <= 0) {
    const lx = laneCentre(g, REGIONS.indexOf(p.organ.region));
    const grad = ctx.createLinearGradient(0, p.y, 0, binTop);
    grad.addColorStop(0, `rgba(${c.accentRgb},0)`);
    grad.addColorStop(1, `rgba(${c.accentRgb},0.07)`);
    ctx.fillStyle = grad;
    ctx.fillRect(lx - bw / 2 + 8, p.y, bw - 16, Math.max(0, binTop - p.y));
  }
  const blink = Math.sin(t * 2.1 + p.spin * 9) > 0.985 ? 1 : 0;
  drawOrgan(ctx, p.organ, p.x, p.y, size, tilt, "calm", blink);

  // name tag
  ctx.font = `500 12px "Geist Variable", system-ui, sans-serif`;
  const label = p.organ.name;
  const tw = ctx.measureText(label).width + 16;
  roundRect(ctx, p.x - tw / 2, p.y + size + 6, tw, 20, 10);
  ctx.fillStyle = c.tagBg;
  ctx.fill();
  ctx.fillStyle = c.tagText;
  ctx.textAlign = "center";
  ctx.textBaseline = "middle";
  ctx.fillText(label, p.x, p.y + size + 16.5);

  // bursts
  for (const b of g.bursts) {
    const k = b.t / 1.1;
    const col = b.ok ? MINT : MISS;
    ctx.globalAlpha = 1 - k;
    for (let i = 0; i < 12; i++) {
      const a = (i / 12) * Math.PI * 2;
      const r = 10 + k * 70;
      ctx.fillStyle = i % 2 ? col : b.colour;
      ctx.beginPath();
      ctx.arc(b.x + Math.cos(a) * r, b.y - 8 + Math.sin(a) * r * 0.6, 2.6 * (1 - k) + 0.5, 0, Math.PI * 2);
      ctx.fill();
    }
    ctx.fillStyle = col;
    ctx.font = b.ok ? `600 20px "Geist Mono Variable", monospace` : `500 14px "Geist Variable", sans-serif`;
    ctx.fillText(b.text, b.x, b.y - 30 - k * 40);
    ctx.globalAlpha = 1;
  }
  ctx.restore();
}

export function OrganSort() {
  const wrap = useRef<HTMLDivElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const hud = useRef<{ score: HTMLSpanElement | null; best: HTMLSpanElement | null; mode: HTMLSpanElement | null; streak: HTMLSpanElement | null }>({
    score: null, best: null, mode: null, streak: null,
  });
  const game = useRef<GameState | null>(null);

  useEffect(() => {
    const c = canvas.current!;
    const ctx = c.getContext("2d")!;
    const dpr = Math.min(2, window.devicePixelRatio || 1);
    const fit = () => {
      if (!wrap.current) return; // the game screen already closed
      const r = wrap.current.getBoundingClientRect();
      if (r.width < 10 || r.height < 10) return;
      c.width = Math.round(r.width * dpr);
      c.height = Math.round(r.height * dpr);
      c.style.width = `${r.width}px`;
      c.style.height = `${r.height}px`;
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      if (!game.current) game.current = newGame(r.width, r.height);
      else resize(game.current, r.width, r.height);
    };
    fit();
    const ro = new ResizeObserver(fit);
    ro.observe(wrap.current!);
    let alive = true;

    let raf = 0;
    let last = performance.now();
    let shownMode = "";
    let shownScore = -1;
    const loop = (now: number) => {
      const g = game.current;
      if (!alive || !g) return;
      step(g, (now - last) / 1000);
      last = now;
      draw(ctx, g, now / 1000);
      // HUD as plain DOM text, updated only when it changes (no React re-render per frame)
      if (g.score !== shownScore) {
        shownScore = g.score;
        if (hud.current.score) hud.current.score.textContent = String(g.score);
        if (hud.current.best) hud.current.best.textContent = String(g.best);
        if (hud.current.streak) hud.current.streak.textContent = g.streak >= 3 ? `${g.streak} in a row` : "";
      }
      if (g.mode !== shownMode) {
        shownMode = g.mode;
        if (hud.current.mode) {
          hud.current.mode.textContent = g.mode === "demo" ? "Autoplay · click to play" : "You're playing · mouse or ← →";
          hud.current.mode.dataset.mode = g.mode;
        }
      }
      raf = requestAnimationFrame(loop);
    };
    raf = requestAnimationFrame(loop);

    const key = (e: KeyboardEvent) => {
      if (!game.current || document.activeElement !== c) return;
      if (e.key === "ArrowLeft" || e.key === "a") { nudge(game.current, -1); e.preventDefault(); }
      if (e.key === "ArrowRight" || e.key === "d") { nudge(game.current, 1); e.preventDefault(); }
    };
    window.addEventListener("keydown", key);
    return () => {
      alive = false;
      cancelAnimationFrame(raf);
      ro.disconnect();
      window.removeEventListener("keydown", key);
    };
  }, []);

  const xOf = (e: PointerEvent) => e.clientX - canvas.current!.getBoundingClientRect().left;

  return (
    <div className="game" ref={wrap}>
      <canvas
        ref={canvas}
        tabIndex={0}
        aria-label="Organ Sort game: steer each organ into the body region it belongs to"
        onPointerDown={(e) => {
          canvas.current!.focus();
          if (game.current) playerInput(game.current, xOf(e));
        }}
        onPointerMove={(e) => {
          if (game.current?.mode === "player") playerInput(game.current, xOf(e));
        }}
      />
      <div className="game-hud">
        <span className="game-mode" ref={(n) => { hud.current.mode = n; }} data-mode="demo">Autoplay · click to play</span>
        <div className="game-score">
          <span className="mono game-score-n" ref={(n) => { hud.current.score = n; }}>0</span>
          <span className="game-best">
            best <span className="mono" ref={(n) => { hud.current.best = n; }}>0</span>
          </span>
          <span className="game-streak" ref={(n) => { hud.current.streak = n; }} />
        </div>
      </div>
    </div>
  );
}
