// The app's mascot: logo, chat avatar and greeter. One picture (assets/mascot.webp)
// with a small SVG layer on top for the parts that move: eyelids (blink, happy eyes),
// the "ping" ticks, and a glow plus a scan line on the screen it holds.
// It floats, blinks, leans toward the pointer and reacts when tapped.
import { useEffect, useId, useRef, useState, type CSSProperties } from "react";
import art from "../assets/mascot.webp";

// All coordinates are in the picture's own pixels (the cut-out is 1156 × 980).
const W = 1156;
const H = 980;
const HEAD = { x: 150, y: 0, s: 700 }; // square crop around the face, for small sizes
const EYES = [
  { cx: 439, cy: 425, rx: 62, ry: 68, from: "#c9dbeb", to: "#e5eef8" },
  { cx: 687, cy: 380, rx: 53, ry: 63, from: "#eef4fb", to: "#e1edf5" },
];
const TICKS = [
  [831, 141, 807, 188],
  [896, 183, 849, 221],
  [906, 260, 870, 264],
];
const SCREEN = "790,482 1125,428 1130,662 785,690";
const MOUTH = { cx: 578, cy: 458 }; // the smile (about 90 × 50)
const FACE = ["#e2edf7", "#eef4fb"]; // skin colour around the eyes and mouth, to paint over them

// Words under the thought bubble while an answer is being made (what really happens, in order).
export const THINKING_STEPS = ["Reading your report…", "Finding the right sentences…", "Putting it in plain words…"];

// Friendly, non-medical lines: no advice, no diagnosis.
const LINES = [
  "Hi! I read your report with you.",
  "Ask me anything about your report.",
  "Everything stays on this Mac.",
  "Click the scan to look around.",
  "Hehe, that tickles!",
  "Your doctor knows you best. I just explain words.",
];

type Props = {
  size: number;
  variant?: "full" | "head";
  mood?: "idle" | "thinking" | "speaking" | "listening";
  follow?: boolean; // lean toward the pointer
  talk?: boolean; // show a speech bubble when tapped
  className?: string;
  label?: string;
};

type Bit = { id: number; x: number; y: number; r: number; kind: "plus" | "dot" };

export function Mascot({ size, variant = "full", mood = "idle", follow = false, talk = false, className = "", label = "Mascot. Tap to say hi" }: Props) {
  const root = useRef<HTMLDivElement>(null);
  const pop = useRef<HTMLDivElement>(null);
  const [blink, setBlink] = useState(false);
  const [happy, setHappy] = useState(false);
  const [bits, setBits] = useState<Bit[]>([]);
  const [line, setLine] = useState<string | null>(null);
  const [aha, setAha] = useState(false);
  const prevMood = useRef(mood);
  const taps = useRef<number[]>([]);
  const timers = useRef<number[]>([]);
  const lineIdx = useRef(0);
  const uid = useId().replace(/[^a-zA-Z0-9]/g, ""); // SVG ids must be unique on the page

  const later = (fn: () => void, ms: number) => {
    timers.current.push(window.setTimeout(fn, ms));
  };

  // Blink every few seconds, sometimes twice.
  useEffect(() => {
    let t = 0;
    const next = () => {
      t = window.setTimeout(() => {
        setBlink(true);
        window.setTimeout(() => setBlink(false), 130);
        if (Math.random() < 0.25) window.setTimeout(() => { setBlink(true); window.setTimeout(() => setBlink(false), 110); }, 260);
        next();
      }, 2200 + Math.random() * 4200);
    };
    next();
    return () => window.clearTimeout(t);
  }, []);

  // Lean a little toward the pointer (CSS variables only, no re-render).
  useEffect(() => {
    if (!follow) return;
    const el = root.current!;
    const move = (e: PointerEvent) => {
      const r = el.getBoundingClientRect();
      const dx = (e.clientX - (r.left + r.width / 2)) / Math.max(200, window.innerWidth / 2);
      const dy = (e.clientY - (r.top + r.height / 2)) / Math.max(200, window.innerHeight / 2);
      const k = (v: number) => Math.max(-1, Math.min(1, v));
      el.style.setProperty("--lean", `${k(dx) * 6}deg`);
      el.style.setProperty("--lx", `${k(dx) * size * 0.025}px`);
      el.style.setProperty("--ly", `${k(dy) * size * 0.02}px`);
    };
    window.addEventListener("pointermove", move);
    return () => window.removeEventListener("pointermove", move);
  }, [follow, size]);

  useEffect(() => () => timers.current.forEach((t) => window.clearTimeout(t)), []);

  // Done thinking: an "aha!" moment (light bulb, happy eyes, a little hop).
  useEffect(() => {
    if (prevMood.current === "thinking" && mood !== "thinking") {
      setAha(true);
      setHappy(true);
      pop.current?.animate(
        [
          { transform: "scale(1) translateY(0)" },
          { transform: "scale(1.06, .94) translateY(3%)", offset: 0.2 },
          { transform: "scale(.97, 1.05) translateY(-10%)", offset: 0.5 },
          { transform: "scale(1) translateY(0)" },
        ],
        { duration: 650, easing: "cubic-bezier(.3,.7,.3,1)" },
      );
      later(() => setHappy(false), 1400);
      later(() => setAha(false), 1700);
    }
    prevMood.current = mood;
  }, [mood]);

  const tap = () => {
    const now = performance.now();
    taps.current = [...taps.current.filter((t) => now - t < 1500), now];
    const spin = taps.current.length >= 4;
    if (spin) taps.current = [];
    pop.current?.animate(
      spin
        ? [{ transform: "rotate(0) scale(1)" }, { transform: "rotate(180deg) scale(.9) translateY(-8%)" }, { transform: "rotate(360deg) scale(1)" }]
        : [
            { transform: "scale(1, 1) translateY(0)" },
            { transform: "scale(1.12, .86) translateY(4%)", offset: 0.18 },
            { transform: "scale(.92, 1.1) translateY(-14%)", offset: 0.45 },
            { transform: "scale(1.04, .97) translateY(0)", offset: 0.75 },
            { transform: "scale(1, 1) translateY(0)" },
          ],
      { duration: spin ? 750 : 620, easing: "cubic-bezier(.3,.7,.3,1)" },
    );
    setHappy(true);
    later(() => setHappy(false), 1300);
    const fresh: Bit[] = Array.from({ length: variant === "head" ? 3 : 6 }, (_, i) => ({
      id: now + i,
      x: 30 + Math.random() * 40,
      y: 10 + Math.random() * 30,
      r: (Math.random() - 0.5) * 70,
      kind: i % 2 ? "dot" : "plus",
    }));
    setBits((b) => [...b, ...fresh]);
    later(() => setBits((b) => b.filter((x) => !fresh.includes(x))), 1100);
    if (talk) {
      setLine(LINES[lineIdx.current++ % LINES.length]);
      later(() => setLine(null), 2600);
    }
  };

  const head = variant === "head";
  const box: CSSProperties = head ? { width: size, height: size } : { width: size, height: (size * H) / W };
  const scale = head ? size / HEAD.s : size / W;
  const artStyle: CSSProperties = {
    width: W * scale,
    height: H * scale,
    left: head ? -HEAD.x * scale : 0,
    top: head ? -HEAD.y * scale + size * 0.04 : 0,
  };

  return (
    <div
      ref={root}
      className={`mascot mascot-${variant} mood-${mood} ${happy ? "is-happy" : ""} ${blink ? "is-blink" : ""} ${className}`}
      style={box}
      role="button"
      tabIndex={0}
      aria-label={label}
      onClick={(e) => {
        e.stopPropagation();
        tap();
      }}
      onKeyDown={(e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          tap();
        }
      }}
    >
      {!head && <div className="mascot-shadow" />}
      <div className="mascot-clip">
        <div className="mascot-lean" style={artStyle}>
          <div className="mascot-float">
            <div className="mascot-pop" ref={pop}>
              <img src={art} alt="" draggable={false} />
              <svg viewBox={`0 0 ${W} ${H}`} aria-hidden="true">
                <defs>
                  {EYES.map((e, i) => (
                    <linearGradient key={i} id={`${uid}lid${i}`} x1="0" x2="1">
                      <stop offset="0" stopColor={e.from} />
                      <stop offset="1" stopColor={e.to} />
                    </linearGradient>
                  ))}
                  <radialGradient id={`${uid}glow`}>
                    <stop offset="0" stopColor="#9ff5d4" stopOpacity=".9" />
                    <stop offset="1" stopColor="#9ff5d4" stopOpacity="0" />
                  </radialGradient>
                  <radialGradient id={`${uid}skin`}>
                    <stop offset="0" stopColor={FACE[1]} />
                    <stop offset="0.72" stopColor={FACE[0]} />
                    <stop offset="1" stopColor={FACE[0]} stopOpacity="0" />
                  </radialGradient>
                  <linearGradient id={`${uid}iris`} x1="0" y1="0" x2="0" y2="1">
                    <stop offset="0" stopColor="#0a2b3b" />
                    <stop offset="0.7" stopColor="#0c3a48" />
                    <stop offset="1" stopColor="#1f8a78" />
                  </linearGradient>
                  <clipPath id={`${uid}screen`}>
                    <polygon points={SCREEN} />
                  </clipPath>
                </defs>

                <ellipse className="m-glow" cx="958" cy="560" rx="250" ry="190" fill={`url(#${uid}glow)`} />
                <g clipPath={`url(#${uid}screen)`}>
                  <rect className="m-scan" x="760" y="400" width="400" height="18" fill="#bdfbe3" />
                </g>

                {EYES.map((e, i) => (
                  <g key={i}>
                    <g className="m-lid">
                      <ellipse cx={e.cx} cy={e.cy} rx={e.rx} ry={e.ry} fill={`url(#${uid}lid${i})`} />
                      <path
                        d={`M${e.cx - e.rx * 0.78} ${e.cy + e.ry * 0.62} Q${e.cx} ${e.cy + e.ry * 1.02} ${e.cx + e.rx * 0.78} ${e.cy + e.ry * 0.62}`}
                        stroke="#16384b"
                        strokeWidth="13"
                        strokeLinecap="round"
                        fill="none"
                      />
                    </g>
                    <g className="m-joy">
                      <ellipse cx={e.cx} cy={e.cy} rx={e.rx} ry={e.ry} fill={`url(#${uid}lid${i})`} />
                      <path
                        d={`M${e.cx - e.rx * 0.7} ${e.cy + e.ry * 0.25} Q${e.cx} ${e.cy - e.ry * 0.75} ${e.cx + e.rx * 0.7} ${e.cy + e.ry * 0.25}`}
                        stroke="#16384b"
                        strokeWidth="15"
                        strokeLinecap="round"
                        fill="none"
                      />
                    </g>
                  </g>
                ))}

                {/* thinking: eyes look up and to the side, one eyebrow up, a sideways "hmm" mouth */}
                <g className="m-ponder">
                  {EYES.map((e, i) => (
                    <ellipse key={i} cx={e.cx} cy={e.cy + 4} rx={e.rx + 22} ry={e.ry + 24} fill={`url(#${uid}skin)`} />
                  ))}
                  <ellipse cx={MOUTH.cx} cy={MOUTH.cy} rx="70" ry="42" fill={`url(#${uid}skin)`} />
                  <g className="m-look">
                    {EYES.map((e, i) => (
                      <g key={i}>
                        <ellipse cx={e.cx} cy={e.cy} rx={e.rx} ry={e.ry} fill={`url(#${uid}iris)`} />
                        <circle cx={e.cx + e.rx * 0.32} cy={e.cy - e.ry * 0.5} r={e.rx * 0.24} fill="#fff" />
                        <circle cx={e.cx - e.rx * 0.3} cy={e.cy + e.ry * 0.05} r={e.rx * 0.09} fill="#fff" opacity=".7" />
                      </g>
                    ))}
                  </g>
                  <path className="m-brow m-brow-up" d={`M${EYES[0].cx - 58} ${EYES[0].cy - 92} Q${EYES[0].cx} ${EYES[0].cy - 150} ${EYES[0].cx + 56} ${EYES[0].cy - 104}`} />
                  <path className="m-brow" d={`M${EYES[1].cx - 50} ${EYES[1].cy - 84} Q${EYES[1].cx} ${EYES[1].cy - 98} ${EYES[1].cx + 50} ${EYES[1].cy - 80}`} />
                  <path className="m-hmm" d={`M${MOUTH.cx - 34} ${MOUTH.cy + 10} Q${MOUTH.cx - 8} ${MOUTH.cy - 2} ${MOUTH.cx + 6} ${MOUTH.cy + 4} T${MOUTH.cx + 40} ${MOUTH.cy - 6}`} />
                </g>

                {/* speaking: the mouth opens and closes */}
                <g className="m-talk">
                  <ellipse cx={MOUTH.cx} cy={MOUTH.cy} rx="64" ry="40" fill={`url(#${uid}skin)`} />
                  <g className="m-jaw">
                    <ellipse cx={MOUTH.cx} cy={MOUTH.cy + 2} rx="36" ry="26" fill="#0a2b3b" />
                    <ellipse cx={MOUTH.cx} cy={MOUTH.cy + 16} rx="20" ry="9" fill="#2c8f80" />
                  </g>
                </g>

                <g className="m-ticks">
                  {TICKS.map(([x1, y1, x2, y2], i) => (
                    <line key={i} x1={x1} y1={y1} x2={x2} y2={y2} stroke="#45c79f" strokeWidth="30" strokeLinecap="round" />
                  ))}
                </g>
              </svg>
            </div>
          </div>
        </div>
      </div>
      {bits.map((b) => (
        <span key={b.id} className={`mascot-bit is-${b.kind}`} style={{ left: `${b.x}%`, top: `${b.y}%`, "--r": `${b.r}deg` } as CSSProperties} />
      ))}
      {line && <div className="mascot-say">{line}</div>}
      {!head && mood === "thinking" && (
        <div className="m-thought" aria-hidden="true">
          <i />
          <i />
          <span className="m-cloud">
            <b />
            <b />
            <b />
          </span>
        </div>
      )}
      {!head && aha && (
        <div className="m-aha" aria-hidden="true">
          <svg viewBox="0 0 24 24" width="22" height="22">
            <path d="M9 18h6M10 21h4M12 3a6 6 0 0 0-3.6 10.8c.7.5 1.1 1.3 1.1 2.2h5c0-.9.4-1.7 1.1-2.2A6 6 0 0 0 12 3z" fill="#fff3b0" stroke="#e8b923" strokeWidth="1.5" strokeLinejoin="round" />
          </svg>
        </div>
      )}
    </div>
  );
}
