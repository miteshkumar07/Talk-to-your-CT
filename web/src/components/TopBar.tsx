import { useEffect, useRef, useState } from "react";
import { applyTheme, savedTheme, type Theme } from "../lib/theme.ts";
import type { SessionInfo } from "../api.ts";
import { Icon } from "./Icon.tsx";
import { Mascot } from "./Mascot.tsx";

type Props = {
  online: boolean | null;
  sessions: SessionInfo[];
  current: string | null;
  opening: string | null;
  busy: boolean;
  onPick: (id: string) => void;
  onDemo: () => void;
  onNew: () => void;
  onDelete: (id: string) => Promise<void>;
};

export function TopBar({ online, sessions, current, opening, busy, onPick, onDemo, onNew, onDelete }: Props) {
  return (
    <header className="topbar">
      <div className="brand">
        <Mascot size={36} variant="head" follow className="brand-mascot" label="Talk to Your CT mascot. Tap to say hi" />
        <span className="wordmark">Talk to Your CT</span>
      </div>

      <ScanPicker sessions={sessions} current={current} opening={opening} disabled={busy || !!opening} onPick={onPick} onDelete={onDelete} />

      <div className="topbar-right">
        <span className={`status-chip ${online === false ? "is-off" : ""}`} title="The scan, the report and the AI all stay on this Mac">
          <Icon name="lock" size={13} />
          {online === false ? "Server offline" : "On-device"}
        </span>
        <ThemeSwitch />
        <button className="btn btn-ghost" onClick={onDemo} disabled={busy}>
          Try the demo
        </button>
        <button className="btn btn-accent" onClick={onNew} disabled={busy}>
          <Icon name="plus" size={15} />
          New scan
        </button>
      </div>
    </header>
  );
}

const DELETABLE = ["error", "partial"]; // failed or unfinished; a ready scan is never deleted from here

function ScanPicker({ sessions, current, opening, disabled, onPick, onDelete }: {
  sessions: SessionInfo[];
  current: string | null;
  opening: string | null;
  disabled: boolean;
  onPick: (id: string) => void;
  onDelete: (id: string) => Promise<void>;
}) {
  const [open, setOpen] = useState(false);
  const [confirm, setConfirm] = useState<string | null>(null); // the session to delete, asked first
  const [deleting, setDeleting] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const [query, setQuery] = useState("");
  const box = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    setConfirm(null);
    setProblem(null);
    const close = (e: MouseEvent) => !box.current?.contains(e.target as Node) && setOpen(false);
    const esc = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    window.addEventListener("mousedown", close);
    window.addEventListener("keydown", esc);
    return () => {
      window.removeEventListener("mousedown", close);
      window.removeEventListener("keydown", esc);
    };
  }, [open]);

  const remove = async (id: string) => {
    setDeleting(true);
    setProblem(null);
    try {
      await onDelete(id);
    } catch (e) {
      setProblem(`${id} could not be deleted: ${(e as Error).message}`);
    }
    setDeleting(false);
    setConfirm(null);
  };

  const shown = sessions.filter((s) => s.id.toLowerCase().includes(query.toLowerCase()));
  const label = opening ? `Opening ${opening}…` : current || "Choose a scan";

  return (
    <div className="picker" ref={box}>
      <button className={`picker-btn ${open ? "is-open" : ""}`} onClick={() => setOpen(!open)} aria-expanded={open} disabled={disabled}>
        <span className={`dot ${current ? "dot-ok" : ""} ${opening ? "dot-busy" : ""}`} />
        <span className={`picker-label ${current || opening ? "" : "is-empty"}`}>{label}</span>
        <span className="picker-count">{sessions.length} saved</span>
        <Icon name="chevron" size={14} />
      </button>
      {open && (
        <div className="popover picker-pop">
          <input autoFocus className="picker-search" aria-label="Find a scan" placeholder="Find a scan…" value={query} onChange={(e) => setQuery(e.target.value)} />
          <div className="picker-list">
            {shown.length === 0 && <div className="picker-empty">No saved scans match.</div>}
            {problem && <div className="picker-problem" role="alert">{problem}</div>}
            {shown.map((s) =>
              s.id === confirm ? (
                <div key={s.id} className="picker-row picker-confirm" role="group" aria-label={`Delete ${s.id}?`}>
                  <span>Delete <span className="mono">{s.id}</span>?</span>
                  <button autoFocus onClick={() => setConfirm(null)} disabled={deleting}>Keep</button>
                  <button className="is-danger" onClick={() => remove(s.id)} disabled={deleting}>{deleting ? "Deleting…" : "Delete"}</button>
                </div>
              ) : (
                <div key={s.id} className="picker-row">
                  <button
                    className={`picker-item ${s.id === current ? "is-current" : ""}`}
                    disabled={s.stage !== "ready"}
                    onClick={() => {
                      setOpen(false);
                      onPick(s.id);
                    }}
                  >
                    <Icon name="scan" size={15} />
                    <span className="mono picker-id">{s.id}</span>
                    <span className="picker-stage">{s.id === current ? "open" : s.stage === "ready" ? "" : s.stage === "error" ? "failed" : s.stage}</span>
                  </button>
                  {DELETABLE.includes(s.stage) && (
                    <button className="picker-delete" onClick={() => setConfirm(s.id)} aria-label={`Delete ${s.id}`} title="Delete this unfinished scan">
                      <Icon name="close" size={13} />
                    </button>
                  )}
                </div>
              ),
            )}
          </div>
        </div>
      )}
    </div>
  );
}

// Light / dark switch (beside "On-device"). The CT viewer itself stays dark, as in radiology software.
function ThemeSwitch() {
  const [theme, setTheme] = useState<Theme>(savedTheme);
  useEffect(() => applyTheme(theme), [theme]);
  const next = theme === "dark" ? "light" : "dark";
  return (
    <button
      className={`theme-switch is-${theme}`}
      onClick={() => setTheme(next)}
      aria-label={`Switch to ${next} mode`}
      title={`Switch to ${next} mode`}
    >
      <span className="theme-knob">
        <Icon name={theme === "dark" ? "moon" : "sun"} size={12} />
      </span>
    </button>
  );
}
