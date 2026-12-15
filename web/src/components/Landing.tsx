// The landing page, at /#welcome.
// Everything on it is real: the CT slice and organ map are from the demo scan (scripts/make_landing_images.py),
// the chat lines are what its report says, and the numbers are measured on this Mac (timings.json, amos_0155).
import { useEffect, useRef, useState, type CSSProperties, type ReactNode } from "react";
import { api } from "../api.ts";
import { Icon } from "./Icon.tsx";
import { Mascot } from "./Mascot.tsx";
import ctUrl from "../assets/landing/ct.webp";
import organsUrl from "../assets/landing/organs.webp";
import kidneyUrl from "../assets/landing/kidney_right.webp";
import liverUrl from "../assets/landing/liver.webp";
import spleenUrl from "../assets/landing/spleen.webp";
import "../landing.css";

const DEMO_ID = "amos_0155";
const FOOTER = "Educational prototype, not a diagnostic or treatment tool.";

// What the demo report (amos_0155) says; the organ lights up while the answer is shown.
const BEATS = [
  { q: "How big is the cyst in my right kidney?", a: "Your report says there is a small cyst in the right kidney, about 6.5 mm across.", organ: "Right kidney", mask: kidneyUrl, src: "Abdomen" },
  { q: "Is my liver okay?", a: "Your report says the liver surface is smooth and its density is uniform, with no abnormal density.", organ: "Liver", mask: liverUrl, src: "Abdomen" },
  { q: "What about my spleen?", a: "Your report says the size and shape of the spleen are normal. Your doctor will tell you what it means for you.", organ: "Spleen", mask: spleenUrl, src: "Abdomen" },
];

const ORGANS = ["Liver", "Right kidney", "Spleen", "Aorta", "Pancreas", "Gallbladder", "Left lung", "Heart", "Stomach",
  "Adrenal glands", "Portal vein", "Bladder", "Vertebrae", "Ribs", "Colon", "Duodenum", "Trachea", "Esophagus",
  "Prostate", "Inferior vena cava", "Hip bones", "Sacrum", "Thyroid", "Small bowel"];

export function Landing() {
  const root = useRef<HTMLDivElement>(null);
  const intro = false; // the welcome intro now plays over the whole site (main.tsx)
  const [hasDemo, setHasDemo] = useState(false);

  useEffect(() => {
    api.sessions().then((s) => setHasDemo(s.some((x) => x.id === DEMO_ID && x.stage === "ready"))).catch(() => {});
  }, []);

  // pointer spotlight + scroll reveal
  useEffect(() => {
    const el = root.current!;
    const move = (e: PointerEvent) => {
      el.style.setProperty("--mx", `${e.clientX}px`);
      el.style.setProperty("--my", `${e.clientY}px`);
    };
    el.addEventListener("pointermove", move);
    const io = new IntersectionObserver(
      (es) => es.forEach((x) => x.isIntersecting && (x.target.classList.add("is-in"), io.unobserve(x.target))),
      { root: el, threshold: 0.18 },
    );
    el.querySelectorAll("[data-reveal]").forEach((n) => io.observe(n));
    return () => {
      el.removeEventListener("pointermove", move);
      io.disconnect();
    };
  }, []);

  const open = (hash: string) => (window.location.hash = hash);
  const demo = () => open(hasDemo ? DEMO_ID : "app");

  return (
    <>
    <div className={`landing ${intro ? "is-waiting" : ""}`} ref={root}>
      <div className="l-spot" aria-hidden="true" />
      <div className="l-grain" aria-hidden="true" />

      <nav className="l-nav">
        <a className="l-brand" href="#">
          <Mascot size={34} variant="head" follow label="Talk to Your CT mascot" />
          <span>Talk to Your CT</span>
        </a>
        <div className="l-nav-right">
          <span className="l-pill"><Icon name="lock" size={12} /> Runs on this Mac</span>
          <button className="l-btn l-btn-ghost" onClick={() => open("app")}>Open the app</button>
        </div>
      </nav>

      <header className="l-hero">
        <div className="l-hero-copy">
          <p className="l-eyebrow"><span className="l-dot" /> Local medical AI · educational prototype</p>
          <h1 className="l-title">
            <span className="l-line"><span>Your CT,</span></span>
            <span className="l-line"><em>explained</em></span>
            <span className="l-line"><span>in plain words.</span></span>
          </h1>
          <p className="l-lead">
            Bring a CT scan and its radiology report. Ask anything, by typing or out loud. A medical AI running entirely
            on this Mac answers from <em>your</em> report, quotes where it read it, and lights up the organ in your scan.
          </p>
          <div className="l-ctas">
            <button className="l-btn l-btn-accent l-btn-big" onClick={demo}>
              {hasDemo ? "Open the demo scan" : "Open the app"} <Icon name="arrow" size={16} />
            </button>
            <button className="l-btn l-btn-ghost l-btn-big" onClick={() => open("app")}>
              <Icon name="plus" size={15} /> Use your own scan
            </button>
          </div>
          <dl className="l-stats">
            <Stat value={0} label="network calls" go={!intro} />
            <Stat value={105} label="organs mapped" go={!intro} />
            <Stat value={6} prefix="~" suffix=" s" label="per answer" go={!intro} />
          </dl>
        </div>
        <Scanner />
      </header>

      <div className="l-marquee" aria-hidden="true">
        <div className="l-marquee-track">
          {[...ORGANS, ...ORGANS].map((o, i) => (
            <span key={i}>{o}<i>+</i></span>
          ))}
        </div>
      </div>

      <section className="l-section">
        <Reveal><p className="l-kicker">How it works</p></Reveal>
        <Reveal><h2 className="l-h2">From scan to <em>conversation</em><br />in about two minutes.</h2></Reveal>
        <div className="l-steps">
          <Step n="01" title="Maps every organ" time="22.6 s" body="TotalSegmentator outlines 105 structures in the scan: organs, vessels and bones, each in its own colour.">
            <div className="l-vis-organs" style={{ backgroundImage: `url(${organsUrl}), url(${ctUrl})` }} />
          </Step>
          <Step n="02" title="Finds what the report describes" time="88 s" body="VoxTell looks for the findings your report mentions, like a nodule or fluid, and marks the spot when it can.">
            <div className="l-vis-spots"><span /><span /><span /></div>
          </Step>
          <Step n="03" title="Answers your questions" time="~6 s" body="MedGemma reads your report and answers in plain words, with the sentences it used, and shows the organ.">
            <div className="l-vis-chat"><span /><span /><span /></div>
          </Step>
        </div>
        <Reveal><p className="l-note">Times measured on a MacBook Air (16 GB) for the demo scan. The models take turns, so they fit in memory.</p></Reveal>
      </section>

      <section className="l-section">
        <Reveal><p className="l-kicker">Made for people, not radiologists</p></Reveal>
        <div className="l-bento">
          <Reveal className="l-card l-card-voice">
            <div className="l-wave" aria-hidden="true">{Array.from({ length: 28 }, (_, i) => <span key={i} style={{ "--i": i } as CSSProperties} />)}</div>
            <h3>Ask out loud</h3>
            <p>Hold the mic and speak. MedGemma hears your question itself, and a calm voice reads the answer back.</p>
          </Reveal>
          <Reveal className="l-card l-card-private">
            <div className="l-zero">0</div>
            <h3>Nothing leaves this Mac</h3>
            <p>No cloud, no account, no tracking. The scan, the report and every model stay on your computer.</p>
          </Reveal>
          <Reveal className="l-card l-card-source">
            <blockquote>
              <span className="l-q-where">Abdomen <Icon name="arrow" size={11} /></span>
              “A non-enhanced low-density cystic lesion with a diameter of about 6.5mm is found in the right kidney, …”
            </blockquote>
            <h3>Every answer shows its source</h3>
            <p>Open the sources under an answer to see the exact report sentences. One click lights them up in the report.</p>
          </Reveal>
          <Reveal className="l-card l-card-safe">
            <div className="l-strike" aria-hidden="true"><s>harmless</s><s>definitely</s><s>nothing to worry about</s></div>
            <h3>Careful words</h3>
            <p>It never reassures or diagnoses. It repeats what the report says and leaves the meaning to your doctor.</p>
          </Reveal>
          <Reveal className="l-card l-card-games">
            <div className="l-game" aria-hidden="true"><span>Liver</span><span>Spleen</span><span>Aorta</span></div>
            <h3>Play while it works</h3>
            <p>Sort and slice organs in two small games while your scan is being processed.</p>
          </Reveal>
        </div>
      </section>

      <section className="l-final">
        <Reveal className="l-final-inner">
          <Mascot size={180} follow talk className="l-final-mascot" />
          <h2 className="l-h2">Ready to read<br /><em>your</em> scan?</h2>
          <div className="l-ctas l-ctas-center">
            <button className="l-btn l-btn-accent l-btn-big" onClick={demo}>
              {hasDemo ? "Open the demo scan" : "Open the app"} <Icon name="arrow" size={16} />
            </button>
          </div>
        </Reveal>
      </section>

      <footer className="l-foot">
        <span>{FOOTER}</span>
        <span className="l-foot-credits">MedGemma 2 · TotalSegmentator · VoxTell · NiiVue · demo scan from AMOS</span>
      </footer>
    </div>
    </>
  );
}

// The hero: a scanner ring around a real CT slice; the organ map sweeps in, and a short chat lights up organs.
function Scanner() {
  const box = useRef<HTMLDivElement>(null);
  const [beat, setBeat] = useState(0);
  const [phase, setPhase] = useState<"ask" | "think" | "answer">("ask");

  useEffect(() => {
    const times = { ask: 1300, think: 1200, answer: 4200 };
    const t = setTimeout(() => {
      if (phase === "ask") setPhase("think");
      else if (phase === "think") setPhase("answer");
      else {
        setBeat((b) => (b + 1) % BEATS.length);
        setPhase("ask");
      }
    }, times[phase]);
    return () => clearTimeout(t);
  }, [phase]);

  const tilt = (e: React.PointerEvent) => {
    const r = box.current!.getBoundingClientRect();
    box.current!.style.setProperty("--rx", `${((e.clientY - r.top) / r.height - 0.5) * -10}deg`);
    box.current!.style.setProperty("--ry", `${((e.clientX - r.left) / r.width - 0.5) * 12}deg`);
  };
  const b = BEATS[beat];

  return (
    <div className="l-scanner" ref={box} onPointerMove={tilt} onPointerLeave={() => { box.current!.style.setProperty("--rx", "0deg"); box.current!.style.setProperty("--ry", "0deg"); }}>
      <div className="l-gantry" aria-hidden="true">
        <span className="l-ring l-ring-1" />
        <span className="l-ring l-ring-2" />
        <span className="l-ring l-ring-3" />
        <span className="l-ticks" />
        <div className="l-slice">
          <img src={ctUrl} alt="" />
          <div className="l-organs" style={{ backgroundImage: `url(${organsUrl})` }} />
          {BEATS.map((x, i) => (
            <div key={x.organ} className={`l-glow ${i === beat && phase === "answer" ? "is-on" : ""}`}
              style={{ maskImage: `url(${x.mask})`, WebkitMaskImage: `url(${x.mask})` }} />
          ))}
          <span className="l-beam" />
        </div>
        <span className="l-label l-label-r">R</span>
        <span className="l-label l-label-a">A</span>
      </div>

      <div className="l-chat" aria-live="off">
        <div key={`q${beat}`} className="l-bubble l-bubble-user">{b.q}</div>
        {phase === "think" && <div className="l-bubble l-bubble-ai l-typing"><span /><span /><span /></div>}
        {phase === "answer" && (
          <div key={`a${beat}`} className="l-bubble l-bubble-ai">
            {b.a}
            <div className="l-bubble-meta">
              <span><Icon name="eye" size={11} /> {b.organ}</span>
              <span>From your report · {b.src}</span>
            </div>
          </div>
        )}
      </div>
      <p className="l-caption">Real demo scan · organ map by TotalSegmentator · answers from its report</p>
    </div>
  );
}

function Reveal({ children, className = "" }: { children: ReactNode; className?: string }) {
  return <div data-reveal className={`l-reveal ${className}`}>{children}</div>;
}

function Step({ n, title, time, body, children }: { n: string; title: string; time: string; body: string; children: ReactNode }) {
  return (
    <Reveal className="l-step">
      <div className="l-step-vis">{children}</div>
      <div className="l-step-head">
        <span className="l-step-n">{n}</span>
        <span className="l-step-time">{time}</span>
      </div>
      <h3>{title}</h3>
      <p>{body}</p>
    </Reveal>
  );
}

// a number that counts up when it scrolls into view
function Stat({ value, label, go, prefix = "", suffix = "" }: { value: number; label: string; go: boolean; prefix?: string; suffix?: string }) {
  const [shown, setShown] = useState(0);
  useEffect(() => {
    if (value === 0 || !go) return;
    const start = performance.now();
    let raf = 0;
    const step = (t: number) => {
      const k = Math.min(1, (t - start) / 1400);
      setShown(Math.round(value * (1 - Math.pow(1 - k, 3))));
      if (k < 1) raf = requestAnimationFrame(step);
    };
    const delay = setTimeout(() => (raf = requestAnimationFrame(step)), 700);
    return () => {
      clearTimeout(delay);
      cancelAnimationFrame(raf);
    };
  }, [value, go]);
  return (
    <div className="l-stat">
      <dt>{prefix}{shown}{suffix}</dt>
      <dd>{label}</dd>
    </div>
  );
}
