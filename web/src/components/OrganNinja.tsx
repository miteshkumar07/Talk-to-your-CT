// Canvas view of Organ Ninja (rules in lib/ninja.ts). Same budget as Organ Sort:
// one canvas, requestAnimationFrame, pixel ratio capped at 2, HUD updated only on change.
import { useEffect, useRef, type PointerEvent } from "react";
import { newNinja, pointerDown, pointerMove, pointerUp, resizeNinja, stepNinja, type NinjaState } from "../lib/ninja.ts";
import { drawArtefact, drawFactCard, drawOrgan } from "../lib/organArt.ts";
import { gameColours } from "../lib/theme.ts";

function draw(ctx: CanvasRenderingContext2D, s: NinjaState) {
  const { w, h } = s;
  const c = gameColours();
  const MINT = c.accent;
  ctx.clearRect(0, 0, w, h);

  // soft dot grid
  ctx.fillStyle = c.dots;
  for (let y = 13; y < h; y += 26) for (let x = 13; x < w; x += 26) ctx.fillRect(x, y, 1.2, 1.2);

  // things
  for (const t of s.things) {
    const size = t.r / 0.9;
    if (!t.organ) {
      drawArtefact(ctx, t.x, t.y, size, t.rot, s.clock, t.scanned >= 0 ? Math.max(0, 1 - t.scanned) : 0);
      continue;
    }
    if (t.scanned >= 0) {
      // happy bounce, then fade
      const k = t.scanned / 1.1;
      const pop = 1 + Math.sin(Math.min(1, t.scanned * 4) * Math.PI) * 0.25;
      ctx.save();
      ctx.globalAlpha = 1 - k * k;
      ctx.strokeStyle = MINT;
      ctx.lineWidth = 2;
      ctx.beginPath();
      ctx.arc(t.x, t.y, size * (1.1 + k * 0.8), 0, Math.PI * 2); // scan ring
      ctx.stroke();
      ctx.restore();
      drawOrgan(ctx, t.organ, t.x, t.y, size * pop, t.rot, "happy", 0, 1 - k * k);
    } else {
      const blink = Math.sin(s.clock * 2.3 + t.id * 1.7) > 0.985 ? 1 : 0;
      drawOrgan(ctx, t.organ, t.x, t.y, size, t.rot, "calm", blink);
    }
  }

  // sparks
  for (const sp of s.sparks) {
    ctx.globalAlpha = 1 - sp.t / 0.7;
    ctx.fillStyle = sp.colour;
    ctx.beginPath();
    ctx.arc(sp.x, sp.y, 2.6, 0, Math.PI * 2);
    ctx.fill();
  }
  ctx.globalAlpha = 1;

  // scanner beam: a tapered glowing line along the recent points
  const tr = s.trail;
  if (tr.length > 1) {
    ctx.save();
    ctx.lineCap = "round";
    ctx.shadowColor = MINT;
    ctx.shadowBlur = 16;
    for (let i = 1; i < tr.length; i++) {
      const k = i / tr.length;
      ctx.strokeStyle = `rgba(${c.beamRgb},${0.25 + k * 0.75})`;
      ctx.lineWidth = 1 + k * 6;
      ctx.beginPath();
      ctx.moveTo(tr[i - 1].x, tr[i - 1].y);
      ctx.lineTo(tr[i].x, tr[i].y);
      ctx.stroke();
    }
    ctx.restore();
  }

  // +1 / combo / ew!
  ctx.textAlign = "center";
  for (const p of s.popups) {
    const k = p.t / 0.9;
    ctx.globalAlpha = 1 - k;
    ctx.fillStyle = p.good ? MINT : c.soft;
    ctx.font = p.good ? `600 18px "Geist Mono Variable", monospace` : `500 13px "Geist Variable", sans-serif`;
    ctx.fillText(p.text, p.x, p.y - k * 36);
  }
  ctx.globalAlpha = 1;

  // fact cards: newest on top, each fades out after ~3 s
  for (const f of s.facts) {
    const a = Math.min(1, f.t * 5) * (f.t > 2.6 ? Math.max(0, 1 - (f.t - 2.6) / 0.6) : 1);
    drawFactCard(ctx, f.x, f.y - Math.min(1, f.t * 4) * 12, f.organ.name, f.organ.fact, f.organ.colour, a, Math.min(300, w * 0.6));
  }
}

export function OrganNinja() {
  const wrap = useRef<HTMLDivElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const game = useRef<NinjaState | null>(null);
  const hud = useRef<{ score: HTMLSpanElement | null; best: HTMLSpanElement | null; mode: HTMLSpanElement | null; streak: HTMLSpanElement | null }>({
    score: null, best: null, mode: null, streak: null,
  });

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
      if (!game.current) game.current = newNinja(r.width, r.height);
      else resizeNinja(game.current, r.width, r.height);
    };
    fit();
    const ro = new ResizeObserver(fit);
    ro.observe(wrap.current!);

    let alive = true;
    let raf = 0;
    let last = performance.now();
    let shownScore = -1, shownMode = "", shownStreak = -1;
    const loop = (now: number) => {
      const g = game.current;
      if (!alive || !g) return;
      stepNinja(g, (now - last) / 1000);
      last = now;
      draw(ctx, g);
      if (g.score !== shownScore) {
        shownScore = g.score;
        if (hud.current.score) hud.current.score.textContent = String(g.score);
        if (hud.current.best) hud.current.best.textContent = String(g.best);
      }
      if (g.streak !== shownStreak) {
        shownStreak = g.streak;
        if (hud.current.streak) hud.current.streak.textContent = g.streak >= 3 ? `${g.streak} in a row` : "";
      }
      if (g.mode !== shownMode) {
        shownMode = g.mode;
        if (hud.current.mode) {
          hud.current.mode.textContent = g.mode === "demo" ? "Autoplay · press and swipe to play" : "You're playing · swipe through organs, dodge the poop 💩";
          hud.current.mode.dataset.mode = g.mode;
        }
      }
      raf = requestAnimationFrame(loop);
    };
    raf = requestAnimationFrame(loop);
    return () => {
      alive = false;
      cancelAnimationFrame(raf);
      ro.disconnect();
    };
  }, []);

  const at = (e: PointerEvent) => {
    const r = canvas.current!.getBoundingClientRect();
    return [e.clientX - r.left, e.clientY - r.top] as const;
  };

  return (
    <div className="game" ref={wrap}>
      <canvas
        ref={canvas}
        aria-label="Organ Ninja game: swipe through the organs to scan them and read a fact; avoid the poop emojis"
        onPointerDown={(e) => {
          canvas.current!.setPointerCapture(e.pointerId);
          if (game.current) pointerDown(game.current, ...at(e));
        }}
        onPointerMove={(e) => game.current && pointerMove(game.current, ...at(e))}
        onPointerUp={() => game.current && pointerUp(game.current)}
        onPointerCancel={() => game.current && pointerUp(game.current)}
      />
      <div className="game-hud">
        <span className="game-mode" ref={(n) => { hud.current.mode = n; }} data-mode="demo">Autoplay · press and swipe to play</span>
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
