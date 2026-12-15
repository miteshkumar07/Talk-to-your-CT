// The welcome intro shown when the website loads, over the app (about 3.5 s, or "Skip intro").
// A greeting for the time of day, the title, and a small scene: a heartbeat line draws the horizon and the
// mascot rides the patient table through a CT scanner, which lights up while it is inside.
import { useEffect, useMemo, useState } from "react";
import art from "../assets/mascot.webp";
import { greeting } from "../lib/greeting.ts";
import "../intro.css";

const SHOW_MS = 3500; // then the intro lifts away
const LEAVE_MS = 750;


// ECG trace across the 1600-wide stage, baseline at y=700
const ECG = "M0 700 H210 l14 -10 l12 10 H262 l8 18 l16 -128 l16 150 l12 -40 l10 10 H560 l18 -16 l18 16 H1010 l14 -10 l12 10 H1052 l8 18 l16 -128 l16 150 l12 -40 l10 10 H1330 l18 -16 l18 16 H1600";

export function Intro({ onDone }: { onDone: () => void }) {
  const [leaving, setLeaving] = useState(false);
  const hello = greeting(new Date().getHours());
  const specks = useMemo(
    () => Array.from({ length: 46 }, (_, i) => ({
      left: (i * 37.7) % 100,
      delay: -((i * 1.37) % 9),
      dur: 7 + ((i * 2.3) % 6),
      size: 6 + ((i * 7) % 9),
      plus: i % 3 === 0,
    })),
    [],
  );

  useEffect(() => {
    const leave = setTimeout(() => setLeaving(true), SHOW_MS);
    return () => clearTimeout(leave);
  }, []);
  useEffect(() => {
    if (!leaving) return;
    const done = setTimeout(onDone, LEAVE_MS);
    return () => clearTimeout(done);
  }, [leaving, onDone]);

  return (
    <div className={`intro-splash ${leaving ? "is-leaving" : ""} tod-${hello.split(" ")[1].toLowerCase()}`} role="dialog" aria-label={`${hello}. Welcome to Talk to Your CT`}>
      <div className="i-sky" aria-hidden="true">
        <span className="i-orb" />
        {specks.map((s, i) => (
          <span key={i} className={s.plus ? "i-plus" : "i-speck"}
            style={{ left: `${s.left}%`, animationDelay: `${s.delay}s`, animationDuration: `${s.dur}s`, width: s.size, height: s.size }} />
        ))}
      </div>

      <div className="i-copy">
        <p className="i-hello">{hello} · welcome</p>
        <h1 className="i-title"><span>Talk to Your</span> <em>CT</em></h1>
        <p className="i-tag">Your scan, explained in plain words.</p>
      </div>

      <div className="i-stage" aria-hidden="true">
        {/* back layer: glow floor, table, heartbeat horizon */}
        <svg className="i-layer" viewBox="0 0 1600 900" preserveAspectRatio="xMidYMax slice">
          <defs>
            <linearGradient id="i-floor" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0" stopColor="rgba(125,226,184,0.10)" />
              <stop offset="1" stopColor="rgba(125,226,184,0)" />
            </linearGradient>
          </defs>
          <rect x="0" y="700" width="1600" height="200" fill="url(#i-floor)" />
          <path className="i-ecg-glow" d={ECG} />
          <path className="i-ecg" d={ECG} />
          <g className="i-table">
            <rect x="470" y="618" width="14" height="82" rx="4" />
            <rect x="1116" y="618" width="14" height="82" rx="4" />
            <rect x="380" y="604" width="840" height="16" rx="8" />
          </g>
        </svg>

        {/* the rider, between the back layer and the scanner */}
        <div className="i-rider"><img src={art} alt="" draggable={false} /></div>

        {/* front layer: the scanner, drawn over the rider so it passes "inside" */}
        <svg className="i-layer" viewBox="0 0 1600 900" preserveAspectRatio="xMidYMax slice">
          <g className="i-gantry">
            <rect x="712" y="370" width="176" height="330" rx="64" className="i-gantry-body" />
            <rect x="730" y="388" width="140" height="294" rx="52" className="i-gantry-inner" />
            <rect x="797" y="404" width="6" height="262" rx="3" className="i-beam" />
            <circle cx="800" cy="398" r="4" className="i-led" />
            <rect x="690" y="690" width="220" height="16" rx="8" className="i-gantry-base" />
          </g>
        </svg>
      </div>

      <button className="i-skip" onClick={() => setLeaving(true)}>Skip intro</button>
    </div>
  );
}
