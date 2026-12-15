import { useEffect, useRef, useState } from "react";
import { Icon } from "./Icon.tsx";

const CT_OK = (n: string) => /\.nii(\.gz)?$/i.test(n);
const REPORT_OK = (n: string) => /\.(txt|pdf|json|md)$/i.test(n);

function size(bytes: number) {
  return bytes > 1e6 ? `${(bytes / 1e6).toFixed(1)} MB` : `${Math.max(1, Math.round(bytes / 1e3))} KB`;
}

function Drop({ title, hint, accept, ok, file, onFile }: {
  title: string;
  hint: string;
  accept: string;
  ok: (name: string) => boolean;
  file: File | null;
  onFile: (f: File) => void;
}) {
  const input = useRef<HTMLInputElement>(null);
  const [over, setOver] = useState(false);
  const [bad, setBad] = useState<string | null>(null);
  const take = (f?: File) => {
    if (!f) return;
    if (!ok(f.name)) return setBad(`${f.name} is not ${hint}`);
    setBad(null);
    onFile(f);
  };
  return (
    <button
      type="button"
      className={`drop ${over ? "is-over" : ""} ${file ? "is-set" : ""} ${bad ? "is-bad" : ""}`}
      onClick={() => input.current?.click()}
      onDragOver={(e) => {
        e.preventDefault();
        setOver(true);
      }}
      onDragLeave={() => setOver(false)}
      onDrop={(e) => {
        e.preventDefault();
        setOver(false);
        take(e.dataTransfer.files[0]);
      }}
    >
      <input ref={input} type="file" accept={accept} hidden onChange={(e) => take(e.target.files?.[0])} />
      <span className="drop-icon">{file ? <Icon name="check" size={18} /> : <Icon name="upload" size={18} />}</span>
      <span className="drop-title">{title}</span>
      {file ? (
        <span className="drop-file mono">
          {file.name} · {size(file.size)}
        </span>
      ) : (
        <span className="drop-hint">{bad || `Drop here or click · ${hint}`}</span>
      )}
    </button>
  );
}

export function UploadDialog({ onClose, onStart }: { onClose: () => void; onStart: (ct: File, report: File) => void }) {
  const [ct, setCt] = useState<File | null>(null);
  const [report, setReport] = useState<File | null>(null);
  const dialog = useRef<HTMLDivElement>(null);
  // the dialog takes the keyboard focus and gives it back when it closes
  useEffect(() => {
    const before = document.activeElement as HTMLElement | null;
    dialog.current?.focus();
    return () => before?.focus();
  }, []);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") return onClose();
      if (e.key !== "Tab") return;
      // Tab stays inside the dialog
      const items = [...(dialog.current?.querySelectorAll<HTMLElement>("button:not(:disabled)") ?? [])];
      const at = items.indexOf(document.activeElement as HTMLElement);
      const next = e.shiftKey ? (at <= 0 ? items.length - 1 : null) : at === items.length - 1 ? 0 : null;
      if (next === null) return;
      e.preventDefault();
      items[next]?.focus();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  return (
    <div className="scrim" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div ref={dialog} tabIndex={-1} className="dialog" role="dialog" aria-modal="true" aria-labelledby="upload-title">
        <button className="icon-btn dialog-close" onClick={onClose} aria-label="Close">
          <Icon name="close" size={16} />
        </button>
        <p className="eyebrow">New scan</p>
        <h2 id="upload-title">Add a CT and its report</h2>
        <p className="lede-sm">Both files are processed on this Mac in about two minutes. Nothing is uploaded to the internet.</p>
        <div className="drops">
          <Drop title="CT scan" hint=".nii or .nii.gz" accept=".nii,.nii.gz,.gz" ok={CT_OK} file={ct} onFile={setCt} />
          <Drop title="Radiology report" hint=".txt, .pdf or .json" accept=".txt,.pdf,.json,.md" ok={REPORT_OK} file={report} onFile={setReport} />
        </div>
        <div className="dialog-actions">
          <button className="btn btn-ghost" onClick={onClose}>
            Cancel
          </button>
          <button className="btn btn-accent" disabled={!ct || !report} onClick={() => ct && report && onStart(ct, report)}>
            Process scan
            <Icon name="send" size={15} />
          </button>
        </div>
      </div>
    </div>
  );
}
