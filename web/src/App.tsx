import { useCallback, useEffect, useRef, useState } from "react";
import { ResizeHandle, useChatWidth } from "./components/ResizeHandle.tsx";
import { api, type ChatTurn, type Findings, type Organs, type Report, type SessionInfo, type Started, type Status, type Summary } from "./api.ts";
import { CTViewer, type Hover, type ViewMode, type WindowPreset } from "./lib/viewer.ts";
import { suggestionsFor, windowFor, type Focus } from "./lib/focus.ts";
import { TopBar } from "./components/TopBar.tsx";
import { ViewerStage } from "./components/ViewerStage.tsx";
import { SidePanel, type Msg, type Tab } from "./components/SidePanel.tsx";
import { UploadDialog } from "./components/UploadDialog.tsx";
import type { Pipeline } from "./components/Processing.tsx";
import { speaker } from "./lib/voice.ts";
import { latestOnly } from "./lib/latest.ts";
import { followStatus, LostContact, processingSession } from "./lib/poll.ts";
import { chatErrorText, scanFromHash } from "./lib/text.ts";

// openedAs: a new number every time a scan is opened. failed: parts of it that could not be loaded ("report", ...)
export type Scan = { id: string; openedAs: number; failed: string[]; organs: Organs; report: Report | null; status: Status; findings: Findings | null };
export type SummaryState = { state: "idle" | "loading" | "done" | "error"; data?: Summary; error?: string };

let msgId = 0;
const nextId = () => ++msgId;
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

// paused: the welcome intro is still playing; loading a CT now would make its animation stutter.
export default function App({ paused = false }: { paused?: boolean }) {
  const viewer = useRef<CTViewer | null>(null);
  if (!viewer.current) viewer.current = new CTViewer();
  const v = viewer.current;
  const [chatWidth, setChatWidth] = useChatWidth();

  const [online, setOnline] = useState<boolean | null>(null);
  const [sessions, setSessions] = useState<SessionInfo[]>([]);
  const [scan, setScan] = useState<Scan | null>(null);
  const [opening, setOpening] = useState<string | null>(null);
  const [focus, setFocus] = useState<Focus | null>(null);
  const [notFound, setNotFound] = useState<string | null>(null);
  const [hover, setHover] = useState<Hover | null>(null);
  const [view, setView] = useState<ViewMode>("multiplanar");
  const [win, setWin] = useState<WindowPreset>("soft");
  const pickedWin = useRef<WindowPreset | null>(null); // the user's own choice for this scan wins over the automatic one
  const [opacity, setOpacity] = useState(0.45);
  const [tab, setTab] = useState<Tab>("ask");
  const [summary, setSummary] = useState<SummaryState>({ state: "idle" });
  const [messages, setMessages] = useState<Msg[]>([]);
  const [asking, setAsking] = useState(false);
  const [pipeline, setPipeline] = useState<Pipeline | null>(null);
  const [uploadOpen, setUploadOpen] = useState(false);
  const [highlight, setHighlight] = useState<string | null>(null);
  const epoch = useRef(0); // changes whenever the scan on screen changes; late results compare it first
  const openId = useRef<string | null>(null); // the scan on screen
  const pipelineRun = useRef(0); // changes when another pipeline is followed
  const addNotice = (text: string) => setMessages((m) => [...m, { id: nextId(), role: "system", text }]);

  v.onHover = setHover;

  const showWindow = useCallback(
    (w: WindowPreset) => {
      setWin(w);
      v.setWindow(w);
    },
    [v],
  );
  // show organs (and only the findings asked about), in the grey setting that fits them
  const focusOn = useCallback(
    (keys: string[], only: number[] | null = null) => {
      const f = v.focus(keys, only);
      setFocus(f);
      setNotFound(f ? null : "This part is not in the organ map of this scan.");
      if (f && !pickedWin.current) showWindow(windowFor(f));
      return f;
    },
    [v, showWindow],
  );

  const refreshSessions = useCallback(async () => {
    try {
      setSessions(await api.sessions());
      setOnline(true);
    } catch {
      setOnline(false);
    }
  }, []);

  useEffect(() => {
    refreshSessions();
  }, [refreshSessions]);

  // Takes the open scan off the screen. Raising `epoch` makes every answer still on its way for it outdated.
  const closeScan = () => {
    epoch.current++;
    openId.current = null;
    pickedWin.current = null;
    speaker.stop();
    v.clear();
    setScan(null);
    setFocus(null);
    setNotFound(null);
    setHover(null);
    setWin("soft");
    setMessages([]);
    setAsking(false);
    setSummary({ state: "idle" });
    setHighlight(null);
    setTab("ask");
  };

  const loadSummary = async (id: string) => {
    const mine = epoch.current;
    const put = (s: SummaryState) => mine === epoch.current && setSummary(s);
    put({ state: "loading" });
    try {
      const data = await api.summary(id);
      put(data.text ? { state: "done", data } : { state: "error", data, error: "no summary" });
    } catch (e) {
      put({ state: "error", error: (e as Error).message });
    }
  };

  // the scan named in the address (#amos_0144); `hash` is the last one asked for
  const [hash, setHash] = useState(() => scanFromHash(window.location.hash));
  const setAddress = (id: string) => {
    window.history.replaceState(null, "", `#${id}`);
    setHash(id);
  };

  // Download first, then swap everything at once, so header, report and volumes always belong to one scan.
  // Runs through latestOnly. It uses only refs, setters and the viewer, so the first render's copy stays valid.
  const openNow = async (id: string, signal: AbortSignal): Promise<boolean> => {
    try {
      const s = await api.session(id, signal);
      const volumes = await v.download(id, !!s.status.has_seg, !!s.findings, "soft", signal);
      if (signal.aborted) return false;
      closeScan();
      v.show(volumes, s.organs, s.findings);
      openId.current = id;
      setScan({ id, openedAs: epoch.current, ...s });
      setAddress(id);
      const missing = s.failed.filter((x) => x !== "report"); // the Report tab says it itself
      if (missing.length) addNotice(`The ${missing.join(" and ")} of this scan could not be loaded, so the viewer shows less than usual. Open the scan again to retry.`);
      if (s.status?.stage === "ready") void fetch("/api/warmup", { method: "POST" }).catch(() => {}); // load MedGemma now, not at the first question
      if (s.report?.sentences) void loadSummary(id);
      else setSummary({ state: "error", error: s.failed.includes("report") ? "the report could not be loaded" : "this scan has no report sentences" });
      return true;
    } catch (e) {
      if (signal.aborted) return false;
      const still = openId.current; // null if the new scan broke while it was being shown
      if (still) setAddress(still);
      else {
        closeScan();
        setHash(""); // do not try the broken scan again by itself
      }
      setNotFound(`Could not open ${id} (${(e as Error).message}).${still ? ` ${still} is still open.` : ""}`);
      return false;
    } finally {
      if (!signal.aborted) setOpening(null);
    }
  };
  const [opener] = useState(() => latestOnly(openNow));

  const openScan = useCallback(
    (id: string) => {
      setOpening(id);
      setHash(id);
      setNotFound(null);
      return opener.request(id);
    },
    [opener],
  );

  // leaving the app (#welcome): nothing may finish in the background
  useEffect(
    () => () => {
      opener.cancel();
      pipelineRun.current++;
      epoch.current++;
      speaker.stop();
    },
    [opener],
  );

  // after a reload, or when the address changes
  useEffect(() => {
    const on = () => setHash(scanFromHash(window.location.hash));
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);
  useEffect(() => {
    if (!online || pipeline || paused) return;
    const running = scan || opening ? null : processingSession(sessions, hash);
    if (running) void runPipeline(running, async () => ({ session_id: running }), true);
    else if (hash && hash !== (opening ?? scan?.id) && sessions.some((s) => s.id === hash && s.stage === "ready")) void openScan(hash);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [hash, online, sessions, paused]);

  const resetView = useCallback(() => {
    v.reset();
    setFocus(null);
    setNotFound(null);
    if (!pickedWin.current) showWindow("soft");
  }, [v, showWindow]);

  const ask = useCallback(
    async (question: string, spoken = false) => {
      if (!scan || asking) return;
      speaker.stop();
      const mine = epoch.current;
      const pending = nextId();
      setMessages((m) => [...m, { id: nextId(), role: "user", text: question, spoken }, { id: pending, role: "thinking" }]);
      setAsking(true);
      try {
        const turn: ChatTurn = await api.chat(scan.id, question, focus?.keys[0] ?? null);
        if (mine !== epoch.current) return; // another scan is open now: this answer is not about it
        // a spoken question gets a spoken answer (local Kokoro voice);
        // a typed one is only shown, with a Listen button under it
        if (spoken) void speaker.speak(`m${pending}`, turn.answer.answer);
        const act = turn.ui_action || {};
        let shown: string | undefined;
        if (act.type === "focus_organ" && act.organ_key) {
          const keys = act.organ_keys || [act.organ_key];
          const f = focusOn(keys, act.finding_items ?? null);
          shown = f ? f.title : undefined;
          setMessages((m) => m.map((x) => (x.id === pending ? { id: pending, role: "assistant", turn, organKeys: f ? keys : undefined, shown } : x)));
        } else {
          if (act.type === "not_found") {
            v.reset();
            setFocus(null);
            setNotFound(act.reason || "Not found in this scan's organ map.");
          }
          setMessages((m) => m.map((x) => (x.id === pending ? { id: pending, role: "assistant", turn } : x)));
        }
      } catch (e) {
        if (mine !== epoch.current) return;
        setMessages((m) => m.map((x) => (x.id === pending ? { id: pending, role: "system", text: chatErrorText(e) } : x)));
      } finally {
        if (mine === epoch.current) setAsking(false);
      }
    },
    [scan, asking, focus, v, focusOn],
  );

  // Run the pipeline on this Mac and show each stage; when it is ready, open the scan.
  // resumed: the scan was already processing when the page was loaded, so it is only followed.
  const runPipeline = useCallback(
    async (name: string, start: () => Promise<Started>, resumed = false) => {
      const run = ++pipelineRun.current;
      const alive = () => run === pipelineRun.current;
      opener.cancel();
      setOpening(null);
      setUploadOpen(false);
      let startedAt = performance.now();
      setPipeline({ name, startedAt, status: null });
      try {
        const { session_id: sid, upload_s } = await start();
        if (!alive()) return;
        closeScan();
        setAddress(sid);
        setPipeline({ name, sid, startedAt, uploadS: upload_s, status: null });
        let first = true;
        const ready = await followStatus(() => api.status(sid), {
          alive,
          wait: (failures) => sleep(failures ? 1500 : 700),
          onStatus: (status) => {
            if (first && resumed) {
              const doneS = Object.values(status.done_s ?? {}).reduce((a, b) => a + b, 0);
              startedAt -= (doneS + (status.stage_running_s ?? 0)) * 1000; // about when it really started
            }
            first = false;
            setPipeline((p) => p && { ...p, startedAt, status });
          },
        });
        if (!ready) return;
        const total = (performance.now() - startedAt) / 1000;
        setPipeline((p) => p && { ...p, doneS: total });
        await refreshSessions();
        await sleep(1400);
        if (!alive()) return;
        const opened = await openScan(sid);
        if (!alive()) return;
        setPipeline(null);
        if (opened) addNotice(resumed ? "Your scan is ready." : `Your scan is ready — processed in ${total.toFixed(0)} s on this Mac.`);
      } catch (e) {
        if (!alive()) return;
        setPipeline((p) => p && { ...p, error: (e as Error).message, lostContact: e instanceof LostContact });
        void refreshSessions(); // a failed scan can be deleted in the scan list
      }
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [opener, openScan, refreshSessions],
  );

  // failed or unfinished sessions only (see the scan list)
  const deleteSession = useCallback(
    async (id: string) => {
      try {
        await api.remove(id);
      } finally {
        await refreshSessions();
      }
    },
    [refreshSessions],
  );

  // a cited sentence (finding or impression line) opens the Report tab on it
  const citeClick = useCallback(
    (id: string) => {
      const r = scan?.report;
      if (!r?.sentences?.some((s) => s.id === id) && !r?.impression?.some((s) => s.id === id)) return;
      setHighlight(id);
      setTab("report");
    },
    [scan],
  );

  const busy = !!pipeline && !pipeline.error;

  return (
    <div className="app">
      <TopBar
        online={online}
        sessions={sessions}
        current={scan?.id ?? null}
        opening={opening}
        busy={busy}
        onPick={openScan}
        onDemo={() => runPipeline("the demo scan (AMOS 0155)", api.demo)}
        onNew={() => setUploadOpen(true)}
        onDelete={deleteSession}
      />
      <main className="workspace" style={chatWidth ? { gridTemplateColumns: `minmax(0, 1fr) 8px ${chatWidth}px` } : undefined}>
        <ViewerStage
          viewer={v}
          scan={scan}
          opening={opening}
          focus={focus}
          notFound={notFound}
          hover={hover}
          view={view}
          win={win}
          opacity={opacity}
          pipeline={pipeline}
          sessions={sessions}
          onView={(m) => {
            setView(m);
            v.setView(m);
          }}
          onWin={(w) => {
            pickedWin.current = w;
            showWindow(w);
          }}
          onOpacity={(x) => {
            setOpacity(x);
            v.setMaskOpacity(x);
          }}
          onReset={resetView}
          onDismissNotFound={() => setNotFound(null)}
          onClosePipeline={() => {
            setPipeline(null);
            void refreshSessions(); // follows the scan again if it is still processing
          }}
          onPick={openScan}
          onDemo={() => runPipeline("the demo scan (AMOS 0155)", api.demo)}
          onNew={() => setUploadOpen(true)}
        />
        <ResizeHandle width={chatWidth} onWidth={setChatWidth} />
        <SidePanel
          key={scan?.openedAs ?? 0}
          scan={scan}
          tab={tab}
          onTab={setTab}
          summary={summary}
          messages={messages}
          asking={asking}
          suggestions={scan ? suggestionsFor(scan.findings, scan.organs) : []}
          highlight={highlight}
          onAsk={ask}
          onShowOrgans={focusOn}
          onCite={citeClick}
          busy={busy || !!opening}
        />
      </main>
      {uploadOpen && (
        <UploadDialog onClose={() => setUploadOpen(false)} onStart={(ct, rep) => runPipeline(ct.name, () => api.upload(ct, rep))} />
      )}
    </div>
  );
}
