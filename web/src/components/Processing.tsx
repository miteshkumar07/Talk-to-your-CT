import { useEffect, useState } from "react";
import type { Status } from "../api.ts";
import { Icon } from "./Icon.tsx";
import { GamePanel } from "./GamePanel.tsx";

export type Pipeline = {
  name: string;
  sid?: string;
  startedAt: number;
  uploadS?: number;
  status: Status | null;
  doneS?: number;
  error?: string;
  lostContact?: boolean; // the server stopped answering; the scan itself may still be running
};

const STEPS: [string, string, string][] = [
  ["upload", "Receive the files", "CT and report copied to the local server"],
  ["preprocess", "Check the scan", "validate, orient, store"],
  ["segment", "Find the organs", "TotalSegmentator on the Apple GPU"],
  ["organ_index", "Measure each organ", "size, position and centre"],
  ["report", "Read the report", "split into numbered sentences"],
  ["findings", "Mark the findings", "VoxTell; unsure marks are dropped"],
  ["ready", "Open the scan", "then MedGemma writes the summary"],
];

export function Processing({ pipeline, onClose }: { pipeline: Pipeline; onClose: () => void }) {
  const [now, setNow] = useState(performance.now());
  useEffect(() => {
    if (pipeline.doneS || pipeline.error) return;
    const t = setInterval(() => setNow(performance.now()), 100);
    return () => clearInterval(t);
  }, [pipeline.doneS, pipeline.error]);

  const st = pipeline.status;
  const stage = !st ? "upload" : st.stage === "starting" ? "preprocess" : st.stage;
  const done: Record<string, number | undefined> = { ...(st?.done_s || {}) };
  if (pipeline.sid) done.upload = pipeline.uploadS ?? 0; // unknown after a page reload
  const order = STEPS.map((s) => s[0]);
  const activeIdx = order.indexOf(stage);
  const firstMissing = order.findIndex((k) => done[k] === undefined);
  const elapsed = pipeline.doneS ?? (now - pipeline.startedAt) / 1000;
  const doneCount = order.filter((k) => done[k] !== undefined).length + (stage === "ready" ? 1 : 0);
  const pct = Math.min(100, Math.round((doneCount / STEPS.length) * 100));

  return (
    <div className="processing">
      <div className="processing-game">
        <GamePanel />
      </div>
      <aside className="processing-card glass">
        <div className="processing-head">
          <div>
            <p className="eyebrow">{pipeline.error ? "Stopped" : pipeline.doneS ? "Ready" : "Processing on this Mac"}</p>
            <h2>{pipeline.name}</h2>
          </div>
          <span className="processing-time mono">{elapsed.toFixed(1)}s</span>
        </div>
        <div className="progress">
          <span style={{ width: `${pipeline.error ? 100 : pct}%` }} className={pipeline.error ? "is-error" : ""} />
        </div>
        <ol className="steps">
          {STEPS.map(([key, label, detail], i) => {
            const isDone = done[key] !== undefined || (key === "ready" && stage === "ready");
            const failed = !!pipeline.error && i === firstMissing;
            const active = !isDone && !failed && i === activeIdx;
            const extra =
              key === "organ_index" && st?.num_organs ? `${st.num_organs} structures found`
              : key === "segment" && st?.segment_peak_rss_gb ? `${detail} · ${st.segment_peak_rss_gb} GB peak`
              : detail;
            return (
              <li key={key} className={failed ? "is-failed" : isDone ? "is-done" : active ? "is-active" : ""}>
                <span className="step-icon">{failed ? "!" : isDone ? <Icon name="check" size={12} /> : null}</span>
                <span className="step-text">
                  {label}
                  <small>{extra}</small>
                </span>
                <span className="step-time mono">
                  {key === "upload" && pipeline.uploadS === undefined ? "" : isDone && done[key] !== undefined ? `${Number(done[key]).toFixed(1)}s` : active && st?.stage_running_s !== undefined ? `${st.stage_running_s.toFixed(0)}s` : ""}
                </span>
              </li>
            );
          })}
        </ol>
        {pipeline.error ? (
          <div className="processing-error">
            <p role="alert">
              {pipeline.lostContact
                ? `The server does not answer (${pipeline.error}). The scan may still be processing. Check that the app is running, then reload this page.`
                : `Processing failed: ${pipeline.error}`}
            </p>
            <button className="btn btn-ghost" onClick={onClose}>
              Close
            </button>
          </div>
        ) : (
          <p className="processing-note">
            <Icon name="lock" size={12} /> Nothing is uploaded to the internet. Play a round while you wait.
          </p>
        )}
      </aside>
    </div>
  );
}
