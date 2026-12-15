import { useEffect, useRef, useState } from "react";
import type { SessionInfo } from "../api.ts";
import type { Scan } from "../App.tsx";
import { CTViewer, WINDOWS, type Hover, type ViewMode, type WindowPreset } from "../lib/viewer.ts";
import { NOT_MARKED, SPOT_DISCLAIMER, type Focus } from "../lib/focus.ts";
import { Icon } from "./Icon.tsx";
import { Mascot } from "./Mascot.tsx";
import { Processing, type Pipeline } from "./Processing.tsx";

type Props = {
  viewer: CTViewer;
  scan: Scan | null;
  opening: string | null;
  focus: Focus | null;
  notFound: string | null;
  hover: Hover | null;
  view: ViewMode;
  win: WindowPreset;
  opacity: number;
  pipeline: Pipeline | null;
  sessions: SessionInfo[];
  onView: (m: ViewMode) => void;
  onWin: (w: WindowPreset) => void;
  onOpacity: (x: number) => void;
  onReset: () => void;
  onDismissNotFound: () => void;
  onClosePipeline: () => void;
  onPick: (id: string) => void;
  onDemo: () => void;
  onNew: () => void;
};

const VIEWS: [ViewMode, string][] = [
  ["multiplanar", "All"],
  ["axial", "Axial"],
  ["coronal", "Coronal"],
  ["sagittal", "Sagittal"],
  ["render", "3D"],
];

export function ViewerStage(p: Props) {
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => p.viewer.attach(box.current!), [p.viewer]); // leaving the app releases the graphics memory

  const hasScan = !!p.scan;
  const showEmpty = !hasScan && !p.opening && !p.pipeline;

  return (
    <section className="stage" aria-label="CT viewer">
      {/* CTViewer puts its canvas in this box; NiiVue sizes it to 100% */}
      <div ref={box} className={`stage-view ${hasScan ? "is-live" : ""}`} />

      {hasScan && !p.pipeline && (
        <>
          <div className="stage-top">
            <div className="seg glass" role="group" aria-label="View">
              {VIEWS.map(([m, label]) => (
                <button key={m} className={p.view === m ? "is-on" : ""} onClick={() => p.onView(m)}>
                  {label}
                </button>
              ))}
            </div>
            <div className="tools glass">
              <WindowMenu win={p.win} onWin={p.onWin} />
              <span className="tools-sep" />
              <label className="slider" title="How strong the organ colours are">
                <Icon name="layers" size={14} />
                <input type="range" aria-label="Strength of the organ colours" min={0} max={1} step={0.05} value={p.opacity} onChange={(e) => p.onOpacity(parseFloat(e.target.value))} />
              </label>
              <span className="tools-sep" />
              <button className="icon-btn" onClick={p.onReset} aria-label="Reset the view" title="Reset: all organs, no spots, no zoom">
                <Icon name="reset" size={15} />
              </button>
            </div>
          </div>

          {p.focus && <Legend key={p.focus.title} focus={p.focus} onClose={p.onReset} />}

          <div className="readout glass">
            {p.hover ? (
              <>
                <span className={`readout-name ${p.hover.spot ? "is-spot" : ""}`}>{p.hover.spot || p.hover.organ || "No organ here"}</span>
                {p.hover.hu !== null && <span className="mono readout-hu">{p.hover.hu} HU</span>}
              </>
            ) : (
              <span className="readout-hint">Click the scan to inspect · colours are automatic, not lesion outlines</span>
            )}
          </div>
        </>
      )}

      {p.notFound && (
        <div className="toast" role="status">
          <span>{p.notFound}</span>
          <button className="icon-btn" onClick={p.onDismissNotFound} aria-label="Dismiss">
            <Icon name="close" size={14} />
          </button>
        </div>
      )}

      {p.opening && !p.pipeline && (
        <div className="stage-loading">
          <div className="spinner" />
          <span>Opening {p.opening}…</span>
        </div>
      )}

      {showEmpty && <EmptyState sessions={p.sessions} onPick={p.onPick} onDemo={p.onDemo} onNew={p.onNew} />}

      {p.pipeline && <Processing pipeline={p.pipeline} onClose={p.onClosePipeline} />}

    </section>
  );
}

function WindowMenu({ win, onWin }: { win: WindowPreset; onWin: (w: WindowPreset) => void }) {
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const close = (e: MouseEvent) => !box.current?.contains(e.target as Node) && setOpen(false);
    window.addEventListener("mousedown", close);
    return () => window.removeEventListener("mousedown", close);
  }, [open]);
  return (
    <div className="menu" ref={box}>
      <button className="menu-btn" onClick={() => setOpen(!open)} title="Contrast (CT window)">
        <Icon name="contrast" size={14} />
        {WINDOWS[win].label}
        <Icon name="chevron" size={12} />
      </button>
      {open && (
        <div className="popover menu-pop">
          {(Object.keys(WINDOWS) as WindowPreset[]).map((k) => (
            <button
              key={k}
              className={k === win ? "is-on" : ""}
              onClick={() => {
                onWin(k);
                setOpen(false);
              }}
            >
              {WINDOWS[k].label}
              {k === win && <Icon name="check" size={14} />}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

const rgb = (c: number[]) => `rgb(${c[0]}, ${c[1]}, ${c[2]})`;

function Legend({ focus, onClose }: { focus: Focus; onClose: () => void }) {
  // folded: title and colour dots only, so the legend does not cover the image
  const [folded, setFolded] = useState(false);
  return (
    <div className={`legend glass ${folded ? "is-folded" : ""}`}>
      <div className="legend-head">
        <button className="legend-kicker" onClick={() => setFolded(!folded)} title={folded ? "Show details" : "Fold"}>
          Showing
          <Icon name="chevron" size={12} className="legend-chev" />
        </button>
        <button className="icon-btn" onClick={onClose} title="Back to all organs">
          <Icon name="close" size={13} />
        </button>
      </div>
      <div className="legend-title">
        {focus.title}
        {folded && (
          <span className="legend-dots">
            {focus.rows.map((r, i) => (
              <span key={i} className="swatch" style={r.colour ? { background: rgb(r.colour) } : { border: "1.5px dashed var(--muted)" }} />
            ))}
          </span>
        )}
      </div>
      {focus.wholeOrgan && !folded && <div className="legend-note">Whole organ shown, not an exact spot</div>}
      {focus.rows.length > 0 && !folded && (
        <ul className="legend-rows">
          {focus.rows.map((r, i) => (
            <li key={i} className={r.colour ? "" : "is-unmarked"}>
              <span className="swatch" style={r.colour ? { background: rgb(r.colour), boxShadow: `0 0 10px ${rgb(r.colour)}` } : undefined} />
              <span className="legend-name">
                {r.name}
                {r.sizeMm ? <span className="legend-size"> · ~{r.sizeMm} mm</span> : null}
                {!r.colour && <span className="legend-why">{NOT_MARKED}</span>}
              </span>
            </li>
          ))}
        </ul>
      )}
      {focus.rows.some((r) => r.colour) && !folded && <div className="legend-foot">{SPOT_DISCLAIMER}</div>}
    </div>
  );
}

function EmptyState({ sessions, onPick, onDemo, onNew }: { sessions: SessionInfo[]; onPick: (id: string) => void; onDemo: () => void; onNew: () => void }) {
  const recent = sessions.filter((s) => s.stage === "ready").slice(-4).reverse();
  return (
    <div className="empty">
      <div className="empty-rings" aria-hidden="true">
        <span />
        <span />
        <span />
        <i />
      </div>
      <div className="empty-hero">
        <Mascot size={300} follow talk />
      </div>
      <div className="empty-copy">
        <p className="eyebrow">Your scan, explained</p>
        <h1>
          See what your CT report <em>is talking about.</em>
        </h1>
        <p className="lede">
          Organs are found automatically, findings from your report are marked on the scan where the software is sure, and
          every answer points back to the sentence it came from. Nothing leaves this Mac.
        </p>
        <div className="empty-actions">
          <button className="btn btn-accent btn-lg" onClick={onNew}>
            <Icon name="upload" size={16} />
            Open a new scan
          </button>
          <button className="btn btn-ghost btn-lg" onClick={onDemo}>
            <Icon name="play" size={14} />
            Run the demo
          </button>
        </div>
        {recent.length > 0 && (
          <div className="empty-recent">
            <span>Recent</span>
            {recent.map((s) => (
              <button key={s.id} className="pill mono" onClick={() => onPick(s.id)}>
                {s.id}
              </button>
            ))}
          </div>
        )}
      </div>
      <ol className="empty-steps">
        <li>
          <b>01</b>
          <span>
            <strong>Find the organs</strong>
            107 structures, in about 30 seconds
          </span>
        </li>
        <li>
          <b>02</b>
          <span>
            <strong>Mark the findings</strong>
            only where the software is sure
          </span>
        </li>
        <li>
          <b>03</b>
          <span>
            <strong>Ask in plain words</strong>
            answers cite your report
          </span>
        </li>
      </ol>
    </div>
  );
}
