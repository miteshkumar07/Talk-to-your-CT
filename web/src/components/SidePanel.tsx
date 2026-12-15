import { useEffect, useLayoutEffect, useRef, useState, useSyncExternalStore } from "react";
import { api, type ChatTurn } from "../api.ts";
import type { Scan, SummaryState } from "../App.tsx";
import { regionTitle, reportRegions, sourceLabel, sourceRegions } from "../lib/report.ts";
import { Icon } from "./Icon.tsx";
import { Mascot, THINKING_STEPS } from "./Mascot.tsx";
import { Recorder, speaker } from "../lib/voice.ts";
import { MAX_QUESTION, questionProblem } from "../lib/text.ts";

export type Tab = "ask" | "summary" | "report";
export type Msg =
  | { id: number; role: "user"; text: string; spoken?: boolean }
  | { id: number; role: "system"; text: string }
  | { id: number; role: "thinking" }
  | { id: number; role: "assistant"; turn: ChatTurn; organKeys?: string[]; shown?: string };

type Props = {
  scan: Scan | null;
  tab: Tab;
  onTab: (t: Tab) => void;
  summary: SummaryState;
  messages: Msg[];
  asking: boolean;
  suggestions: string[];
  highlight: string | null;
  onAsk: (q: string, spoken?: boolean) => void;
  onShowOrgans: (keys: string[], only?: number[] | null) => void;
  onCite: (id: string) => void;
  busy: boolean;
};

// Which answer the local voice is reading right now ("m<id>"), or null.
const useSpeaking = () => useSyncExternalStore((fn) => speaker.subscribe(fn), () => speaker.current);

// Fixed wording (safety rules)
const SUMMARY_NOTE = "Made by a local AI from your report text. It can leave things out. Your doctor will tell you what it means for you.";
const FOOTER = "Educational prototype, not a diagnostic or treatment tool.";

// The question being written. `spoken`: it came from the microphone, so its answer is read aloud.
type Draft = { text: string; spoken: boolean };

// App gives this panel a new key for every opened scan, so a draft or a recording never moves to another scan.
export function SidePanel(p: Props) {
  const [draft, setDraft] = useState<Draft>({ text: "", spoken: false }); // kept here so it survives a change of tab
  const tabs: [Tab, string, string][] = [
    ["ask", "Ask", "chat"],
    ["summary", "Summary", "spark"],
    ["report", "Report", "doc"],
  ];
  return (
    <aside className="panel">
      <nav className="tabs" role="tablist">
        {tabs.map(([t, label, icon]) => (
          <button key={t} role="tab" aria-selected={p.tab === t} className={p.tab === t ? "is-on" : ""} onClick={() => p.onTab(t)}>
            <Icon name={icon} size={14} />
            {label}
          </button>
        ))}
        <span className="tabs-ink" style={{ transform: `translateX(${tabs.findIndex((x) => x[0] === p.tab) * 100}%)` }} />
      </nav>

      <div className="panel-body">
        {p.tab === "ask" && <AskPane {...p} draft={draft} onDraft={setDraft} />}
        {p.tab === "summary" && <SummaryPane summary={p.summary} report={p.scan?.report ?? null} hasScan={!!p.scan} onCite={p.onCite} />}
        {p.tab === "report" && <ReportPane sentences={p.scan?.report ?? null} failed={!!p.scan?.failed.includes("report")} highlight={p.highlight} />}
      </div>
      <p className="sr-only" role="status" aria-live="polite">{newestAnswer(p.messages)}</p>

      <footer className="panel-foot">{FOOTER}</footer>
    </aside>
  );
}

// What a screen reader announces: the newest answer or notice, not the changing "thinking" lines.
function newestAnswer(messages: Msg[]): string {
  const m = messages[messages.length - 1];
  if (m?.role === "assistant") return [m.turn.answer.answer, m.turn.answer.uncertainty_note].filter(Boolean).join(" ");
  return m?.role === "system" ? m.text : "";
}

function AskPane(p: Props & { draft: Draft; onDraft: (d: Draft) => void }) {
  const { text, spoken: spokenDraft } = p.draft;
  const list = useRef<HTMLDivElement>(null);
  const input = useRef<HTMLTextAreaElement>(null);

  useLayoutEffect(() => {
    list.current?.scrollTo({ top: list.current.scrollHeight, behavior: "smooth" });
  }, [p.messages]);

  const [mic, setMic] = useState<MicState>({ state: "idle", level: 0 });
  // A spoken question is never sent by itself: the transcript waits in the box to be checked and
  // corrected, and is sent with Enter / Send. Its answer is still read aloud (it was asked by voice).
  const problem = questionProblem(text); // a long recording can pass the limit of the box
  const send = (q: string, spoken = spokenDraft) => {
    const t = q.trim();
    if (!t || p.asking || !p.scan || questionProblem(t)) return;
    p.onAsk(t, spoken);
    p.onDraft({ text: "", spoken: false });
  };
  const putDraft = (t: string) => {
    p.onDraft({ text: t, spoken: !!t });
    requestAnimationFrame(() => {
      const el = input.current;
      if (!el) return;
      el.focus();
      el.setSelectionRange(el.value.length, el.value.length);
    });
  };

  const disabled = !p.scan || p.busy;
  const micReady = p.scan?.status?.stage === "ready" && !p.busy; // speaking only once the scan is fully processed
  const speakingKey = useSpeaking();
  const empty = p.messages.filter((m) => m.role !== "system").length === 0;
  // the newest answer (or the one being made) shows the whole mascot, reacting to the chat
  const liveId = [...p.messages].reverse().find((m) => m.role === "assistant" || m.role === "thinking")?.id;

  return (
    <div className="ask">
      <div className="thread" ref={list}>
        {!p.scan && (
          <div className="intro">
            <Mascot size={150} follow talk className="intro-mascot" />
            <h3>Ask about your report</h3>
            <p>Open a scan to start. Questions are answered from your report only, by a model running on this Mac.</p>
          </div>
        )}
        {p.messages.map((m) => (
          <Message
            key={m.id}
            m={m}
            report={p.scan?.report ?? null}
            onShowOrgans={p.onShowOrgans}
            onCite={p.onCite}
            speaking={speakingKey === `m${m.id}`}
            live={m.id === liveId}
            listening={mic.state !== "idle"}
          />
        ))}
        {p.scan && empty && <Briefing summary={p.summary} onMore={() => p.onTab("summary")} />}
      </div>

      {p.scan && !p.asking && (
        <div className="suggest">
          {(empty ? p.suggestions : p.suggestions.slice(0, 2)).map((q) => (
            <button key={q} className="chip" onClick={() => send(q, false)} disabled={disabled}>
              {q}
            </button>
          ))}
        </div>
      )}

      <form
        className={`composer ${disabled ? "is-disabled" : ""} ${mic.state !== "idle" ? "is-live" : ""} ${spokenDraft && mic.state === "idle" ? "is-draft" : ""}`}
        onSubmit={(e) => {
          e.preventDefault();
          send(text);
        }}
        onClick={() => input.current?.focus()}
      >
        <textarea
          ref={input}
          rows={1}
          value={text}
          maxLength={MAX_QUESTION}
          aria-label="Your question about the report"
          disabled={disabled}
          placeholder={p.scan ? "Ask anything about your report…" : "Open a scan to ask a question"}
          onChange={(e) => p.onDraft({ text: e.target.value, spoken: spokenDraft && !!e.target.value.trim() })}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey) {
              e.preventDefault();
              send(text);
            }
          }}
        />
        <MicButton
          disabled={!micReady || p.asking}
          onPartial={(t) => p.onDraft({ text: t, spoken: spokenDraft && !!t })}
          onText={putDraft}
          onFail={putDraft}
          onState={setMic}
        />
        <button className="send" type="submit" disabled={disabled || p.asking || !text.trim() || !!problem} aria-label="Send">
          <Icon name="send" size={16} />
        </button>
      </form>
      <div className="composer-hint">
        {mic.state === "recording" ? (
          <span className="mic-status is-rec">
            <span className="mic-level" style={{ transform: `scaleX(${0.08 + mic.level * 0.92})` }} />
            Listening… the text appears as you speak · release when you are done
          </span>
        ) : mic.state === "hearing" ? (
          <span className="mic-status">MedGemma is listening to your question…</span>
        ) : text.length >= MAX_QUESTION ? (
          <span className="mic-status is-err" role="status">{problem ?? `A question can have up to ${MAX_QUESTION} characters.`}</span>
        ) : spokenDraft && !mic.error ? (
          <span className="mic-status is-draft">Check what MedGemma heard, fix it if needed, then press Enter to send</span>
        ) : mic.error ? (
          <span className="mic-status is-err" role="status">{mic.error}</span>
        ) : (
          <span>
            <Icon name="lock" size={11} /> MedGemma on this Mac · hold <Icon name="mic" size={11} /> to speak
          </span>
        )}
      </div>
    </div>
  );
}

function Briefing({ summary, onMore }: { summary: SummaryState; onMore: () => void }) {
  return (
    <div className="briefing">
      <p className="eyebrow">In plain words</p>
      {summary.state === "loading" || summary.state === "idle" ? (
        <div className="skeleton">
          <span />
          <span />
          <span style={{ width: "62%" }} />
          <small>Reading your report… the first time also loads the local model.</small>
        </div>
      ) : summary.state === "done" && summary.data?.text ? (
        <>
          <p className="briefing-text">{firstSentences(summary.data.text, 2)}</p>
          <button className="link" onClick={onMore}>
            Read the full summary <Icon name="send" size={12} />
          </button>
        </>
      ) : (
        <p className="muted">No summary for this scan. You can still ask questions or read the report.</p>
      )}
    </div>
  );
}

function firstSentences(text: string, n: number) {
  const parts = text.match(/[^.!?]+[.!?]+/g) || [text];
  const out = parts.slice(0, n).join("").trim();
  return parts.length > n ? `${out} …` : out;
}

type MessageProps = {
  m: Msg;
  report: Scan["report"];
  onShowOrgans: (k: string[], only?: number[] | null) => void;
  onCite: (id: string) => void;
  speaking: boolean;
  live: boolean; // newest AI row: whole mascot
  listening: boolean; // the mic is on
};

// The AI's avatar. The thinking row and its answer have the same key, so this stays the same
// mascot: it thinks, has an "aha!" when the answer arrives, talks while reading aloud, listens to the mic.
function Avatar({ live, mood }: { live: boolean; mood: "idle" | "thinking" | "speaking" | "listening" }) {
  const label = { thinking: "MedGemma is thinking", speaking: "Reading the answer aloud", listening: "Listening", idle: undefined }[mood];
  return live ? (
    <Mascot size={72} mood={mood} className="ai-avatar is-live" label={label} />
  ) : (
    <Mascot size={28} variant="head" mood={mood === "listening" ? "idle" : mood} className="ai-avatar" label={label} />
  );
}

function ThinkingSteps() {
  const [i, setI] = useState(0);
  useEffect(() => {
    const t = window.setInterval(() => setI((x) => Math.min(x + 1, THINKING_STEPS.length - 1)), 2600);
    return () => window.clearInterval(t);
  }, []);
  return (
    <p key={i} className="thinking-step" title="MedGemma is reading your report (the first question also loads the model)">
      {THINKING_STEPS[i]}
    </p>
  );
}

function Message({ m, report, onShowOrgans, onCite, speaking, live, listening }: MessageProps) {
  if (m.role === "user")
    return (
      <div className="msg msg-user">
        {m.spoken && <Icon name="mic" size={12} className="msg-spoken" />}
        {m.text}
      </div>
    );
  if (m.role === "system") return <div className="msg msg-system">{m.text}</div>;
  if (m.role === "thinking")
    return (
      <div className={`msg msg-ai ${live ? "is-live" : ""}`}>
        <Avatar live={live} mood="thinking" />
        <div className="ai-body">
          {live ? (
            <ThinkingSteps />
          ) : (
            <div className="thinking">
              <span />
              <span />
              <span />
            </div>
          )}
        </div>
      </div>
    );
  // Model text is shown as text only, never as HTML.
  const { turn } = m;
  const a = turn.answer;
  const quotes = turn.evidence_quotes || [];
  const s = turn.stats || {};
  return (
    <div className={`msg msg-ai ${live ? "is-live" : ""}`}>
      <Avatar live={live} mood={speaking ? "speaking" : live && listening ? "listening" : "idle"} />
      <div className="ai-body">
        <p className="ai-text">{a.answer}</p>
        {m.shown && m.organKeys && (
          <button className="shown-chip" onClick={() => onShowOrgans(m.organKeys!, turn.ui_action?.finding_items)} title="Show this again in the viewer">
            <Icon name="eye" size={13} />
            Shown in the viewer: {m.shown}
          </button>
        )}
        {a.uncertainty_note && <p className="ai-note">{a.uncertainty_note}</p>}
        {(turn.banned_phrases || []).length > 0 && <p className="ai-note is-warn">Safety check flagged: {turn.banned_phrases!.join(", ")}</p>}
        {quotes.length > 0 && <Sources quotes={quotes} report={report} onCite={onCite} />}
        <div className="ai-foot">
          <button
            className={`listen ${speaking ? "is-on" : ""}`}
            onClick={() => (speaking ? speaker.stop() : speaker.speak(`m${m.id}`, a.answer))}
            title={speaking ? "Stop reading" : "Read this answer aloud (voice on this Mac)"}
          >
            <Icon name={speaking ? "stop" : "volume"} size={13} />
            {speaking ? "Stop" : "Listen"}
          </button>
          {s.model_call !== false && s.latency_s !== undefined && (
            <span
              className="ai-meta mono"
              title={`${s.generation_tokens} tokens at ${s.generation_tps} tok/s · ${s.mlx_peak_gb} GB · network calls: ${s.network_calls}${(s.attempts || 1) > 1 ? ` · ${s.attempts} attempts` : ""}`}
            >
              MedGemma · {s.latency_s}s · on this Mac
            </span>
          )}
        </div>
      </div>
    </div>
  );
}

type MicState = { state: "idle" | "recording" | "hearing"; level: number; error?: string };

// Push-to-talk: hold to record, release to stop. A short tap starts recording; a second tap stops.
// MedGemma 2 hears the recording on this Mac. While you speak, the recording so far is transcribed again
// about once a second (one request at a time) and shown live; on release the whole recording is
// transcribed once more and put in the text box to be checked before sending.
const LIVE_EVERY_MS = 500; // pause between live updates; each update itself takes about 0.5-1 s
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

type MicProps = {
  disabled: boolean;
  onPartial: (t: string) => void;
  onText: (t: string) => void;
  onFail: (heardSoFar: string) => void;
  onState: (s: MicState) => void;
};

function MicButton({ disabled, onPartial, onText, onFail, onState }: MicProps) {
  const rec = useRef<Recorder | null>(null);
  const live = useRef(0); // bumps when a recording ends, so late live results are dropped
  const heard = useRef("");
  const downAt = useRef(0);
  const [state, setState] = useState<MicState["state"]>("idle");
  const set = (s: MicState) => {
    setState(s.state);
    onState(s);
  };

  // Turns the microphone off without using the recording, also while the browser still asks for permission.
  const abort = () => {
    rec.current?.cancel();
    rec.current = null;
    live.current++;
  };
  useEffect(() => abort, []); // another tab of the panel, or another scan
  useEffect(() => {
    const stop = () => {
      if (!rec.current) return;
      abort();
      set({ state: "idle", level: 0 });
    };
    if (disabled) stop(); // e.g. the question was sent, or a scan is opening
    const hidden = () => document.hidden && stop(); // never record in a browser tab nobody looks at
    document.addEventListener("visibilitychange", hidden);
    return () => document.removeEventListener("visibilitychange", hidden);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [disabled]);

  const start = async () => {
    speaker.stop(); // do not record the voice reading an answer
    const r = new Recorder();
    rec.current = r;
    r.onLevel = (level) => rec.current === r && onState({ state: "recording", level });
    set({ state: "recording", level: 0 });
    try {
      if (await r.start()) void liveLoop(r, ++live.current);
    } catch {
      if (rec.current !== r) return; // already released or cancelled
      rec.current = null;
      set({ state: "idle", level: 0, error: "No microphone access. Allow it in the browser to speak a question." });
    }
  };

  const liveLoop = async (r: Recorder, id: number) => {
    heard.current = "";
    let lastSeconds = 0;
    while (rec.current === r && live.current === id) {
      await sleep(LIVE_EVERY_MS);
      const snap = rec.current === r ? r.snapshot() : null;
      if (!snap || snap.seconds < 0.8 || snap.seconds - lastSeconds < 0.4) continue;
      lastSeconds = snap.seconds;
      try {
        const { text } = await api.transcribe(snap.wav);
        if (rec.current === r && live.current === id) {
          heard.current = text;
          onPartial(text);
        }
      } catch {
        // silence or a short pause: keep what was heard so far
      }
    }
  };

  const finish = async () => {
    const r = rec.current;
    if (!r) return;
    if (!r.active) {
      abort(); // released while the browser was still asking for permission
      return set({ state: "idle", level: 0, error: "The microphone was not on yet. Once it is allowed, hold the button again." });
    }
    rec.current = null;
    live.current++;
    const { wav, seconds } = await r.stop();
    if (seconds < 0.4) {
      onPartial("");
      return set({ state: "idle", level: 0, error: "Too short. Hold the button while you speak." });
    }
    set({ state: "hearing", level: 0 });
    try {
      const { text } = await api.transcribe(wav);
      set({ state: "idle", level: 0 });
      onText(text);
    } catch (e) {
      set({ state: "idle", level: 0, error: (e as Error).message });
      onFail(heard.current); // keep the live text so it can be edited and sent by hand
    }
  };

  return (
    <button
      type="button"
      className={`mic mic-${state}`}
      disabled={disabled || state === "hearing"}
      aria-label={state === "recording" ? "Stop recording" : "Speak a question"}
      title={disabled ? "Speaking works once your scan is fully processed" : "Hold to speak a question (or tap to start and tap again to stop). You can check the text before sending."}
      onClick={(e) => {
        e.stopPropagation();
        // detail 0 = not a mouse or touch click: Enter, Space or a screen reader. These start and stop.
        if (e.detail === 0) void (rec.current ? finish() : start());
      }}
      onPointerDown={(e) => {
        e.preventDefault();
        if (state === "recording") return void finish(); // second tap stops
        (e.currentTarget as HTMLElement).setPointerCapture(e.pointerId);
        downAt.current = performance.now();
        void start();
      }}
      onPointerUp={() => {
        if (rec.current && performance.now() - downAt.current > 350) void finish(); // held: release stops
      }}
      onPointerCancel={() => {
        if (!rec.current) return;
        abort();
        set({ state: "idle", level: 0 });
      }}
      onKeyDown={(e) => {
        if (e.repeat && (e.key === "Enter" || e.key === " ")) e.preventDefault(); // a held key counts once
        if (e.key === "Escape" && rec.current) {
          abort();
          onPartial("");
          set({ state: "idle", level: 0 });
        }
      }}
    >
      <Icon name="mic" size={16} />
    </button>
  );
}

// Where an answer (or the summary) comes from: region names when closed, the quoted sentences when open.
// Clicking a quote opens the Report tab with that sentence lit up. Ids are never shown.
function Sources({ quotes, report, onCite, label = "From your report" }: { quotes: { id: string; text: string }[]; report: Scan["report"]; onCite: (id: string) => void; label?: string }) {
  const [open, setOpen] = useState(false);
  return (
    <div className={`sources ${open ? "is-open" : ""}`}>
      <button className="sources-toggle" onClick={() => setOpen(!open)} aria-expanded={open}>
        <Icon name="chevron" size={13} />
        {label}
        <span className="sources-regions">{sourceRegions(quotes.map((q) => q.id), report).join(" · ")}</span>
      </button>
      {open && (
        <ul className="sources-list">
          {quotes.map((q) => (
            <li key={q.id}>
              <button className="quote" onClick={() => onCite(q.id)} title="Show in the report">
                <span className="quote-where">
                  {sourceLabel(q.id, report)}
                  <Icon name="arrow" size={11} />
                </span>
                <span className="quote-text">{q.text}</span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function SummaryPane({ summary, report, hasScan, onCite }: { summary: SummaryState; report: Scan["report"]; hasScan: boolean; onCite: (id: string) => void }) {
  if (!hasScan) return <div className="intro"><h3>Summary</h3><p>Open a scan to see a plain-language summary of its report.</p></div>;
  const d = summary.data;
  const byId = new Map([...(report?.sentences ?? []), ...(report?.impression ?? [])].map((s) => [s.id, s.text]));
  const quotes = (d?.notable_ids || []).filter((id) => byId.has(id)).map((id) => ({ id, text: byId.get(id)! }));
  return (
    <div className="summary">
      <div className="summary-head">
        <p className="eyebrow">Your report in plain words</p>
        {d?.stats?.latency_s !== undefined && <span className="mono muted-xs">{d.cached ? "saved" : `${d.stats.latency_s}s`} · MedGemma</span>}
      </div>
      {summary.state === "done" && d?.text ? (
        <>
          <p className="summary-text">{d.text}</p>
          {quotes.length > 0 && <Sources quotes={quotes} report={report} onCite={onCite} label="Based on" />}
        </>
      ) : summary.state === "error" ? (
        <p className="muted">Could not make a summary ({summary.error}). You can still read the full report.</p>
      ) : (
        <div className="skeleton">
          <span />
          <span />
          <span />
          <span style={{ width: "48%" }} />
          <small>Summarizing your report… the first time also loads the local model.</small>
        </div>
      )}
      <p className="note">{SUMMARY_NOTE}</p>
    </div>
  );
}

function ReportPane({ sentences: report, failed, highlight }: { sentences: Scan["report"]; failed: boolean; highlight: string | null }) {
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!highlight) return;
    box.current?.querySelector(`[data-id="${highlight}"]`)?.scrollIntoView({ block: "center", behavior: "smooth" });
  }, [highlight]);

  if (failed) return <div className="intro"><h3>Report</h3><p role="alert">The report could not be loaded. Open the scan again to retry.</p></div>;
  if (!report) return <div className="intro"><h3>Report</h3><p>Open a scan to read its radiology report.</p></div>;
  if (!report.sentences) {
    const secs = report.sections || (report.text ? { report: report.text } : {});
    return (
      <div className="report" ref={box}>
        {Object.entries(secs).map(([sec, text]) => (
          <section key={sec}>
            <h4>{regionTitle(sec)}</h4>
            <p className="report-text">{text}</p>
          </section>
        ))}
      </div>
    );
  }
  // The report as written, one block per region; each sentence is a span so a citation can light it up.
  const hl = (id: string) => (id === highlight ? "is-hl" : undefined);
  return (
    <div className="report" ref={box}>
      {reportRegions(report).map((r) => (
        <section key={r.key}>
          <h4>{r.title}</h4>
          {r.findings.length > 0 && (
            <p className="report-text">
              {r.findings.map((s, i) => (
                <span key={s.id}>
                  {i > 0 && " "}
                  <span data-id={s.id} className={hl(s.id)}>{s.text}</span>
                </span>
              ))}
            </p>
          )}
          {r.impression.length > 0 && (
            <div className="report-imp">
              <div className="report-imp-label">Impression</div>
              <ol>
                {r.impression.map((s) => (
                  <li key={s.id} data-id={s.id} className={hl(s.id)}>{s.text}</li>
                ))}
              </ol>
            </div>
          )}
        </section>
      ))}
    </div>
  );
}
