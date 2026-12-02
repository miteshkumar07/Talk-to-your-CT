/* Talk to Your CT — Plain JS + NiiVue (0.69.0) local viewer.
 * NiiVue 0.69.0 APIs used here:
 *   Niivue, NVImage.loadFromFile, SLICE_TYPE, MULTIPLANAR_TYPE,
 *   attachToCanvas, loadVolumes, addVolume, setSliceType, setOpacity,
 *   setColormapLabel, setPan2Dxyzmm, vox2mm, mm2frac, updateGLVolume, drawScene,
 *   onLocationChange.
 */

const { Niivue, NVImage, SLICE_TYPE, MULTIPLANAR_TYPE } = window.niivue;

const HU_WINDOWS = {
  soft: [-160, 240],      // WL 40, WW 400
  abdomen: [-120, 240],   // WL 60, WW 360
  lung: [-1350, 150],     // WL -600, WW 1500
  bone: [-500, 1300],     // WL 400, WW 1800
};

// Distinct colors for organ overlays (deterministic by label id)
const ORGAN_PALETTE = [
  [0, 0, 0],
  [239, 68, 68],   [14, 165, 233], [168, 85, 247], [34, 197, 94],
  [245, 158, 11],  [236, 72, 153], [20, 184, 166], [249, 115, 22],
  [99, 102, 241],  [132, 204, 22], [6, 182, 212],  [244, 63, 94],
  [234, 179, 8],   [59, 130, 246], [16, 185, 129], [217, 70, 239],
];

const state = {
  nv: null,
  sessionId: null,
  organs: {},         // organ_key -> { label_id, centroid_mm?, bbox_vox?, display_name? }
  labelToKey: {},     // label_id -> organ_key
  activeRegion: null, // currently focused organ_key
  regionChanged: false, // true when selected region changed since last chat turn
  maskOpacity: 0.45,
  findings: null,     // findings.json: cards (impression first), items (spots / organ changes / text)
  visibleSpots: [],   // finding labels shown now; none until a question is answered
};

// Bright colours for marked spots (findings.nii.gz, label = plan item index + 1); organs stay soft behind them.
const SPOT_PALETTE = [[255, 59, 48], [255, 214, 10], [0, 229, 255], [255, 105, 180], [255, 149, 0], [52, 199, 89]];
const SPOT_NAMES = ["red", "yellow", "cyan", "pink", "orange", "green"];
const NOT_MARKED = "I could not mark the exact spot";

const el = (id) => document.getElementById(id);

function colorForLabel(labelId) {
  if (labelId <= 0) return [0, 0, 0];
  return ORGAN_PALETTE[((labelId - 1) % (ORGAN_PALETTE.length - 1)) + 1];
}

function formatOrganName(key) {
  const entry = state.organs[key];
  if (entry && entry.display_name) return entry.display_name;
  return key.replace(/_/g, " ");
}

function showFocusBanner(text, isWarn = false) {
  const banner = el("focusBanner");
  if (!text) {
    banner.classList.add("hidden");
    return;
  }
  banner.textContent = text;
  banner.classList.toggle("warn", isWarn);
  banner.classList.remove("hidden");
}

function appendMessage(role, text, meta = "") {
  const box = el("chatMessages");
  const div = document.createElement("div");
  div.className = `msg msg-${role}`;
  div.textContent = text;
  if (meta) {
    const m = document.createElement("div");
    m.className = "msg-meta";
    m.textContent = meta;
    div.appendChild(m);
  }
  box.appendChild(div);
  box.scrollTop = box.scrollHeight;
  return div;
}

async function initViewer() {
  const nv = new Niivue({
    isRadiologicalConvention: true,
    dragAndDropEnabled: true,
    backColor: [0.055, 0.059, 0.063, 1],
    loadingText: "", // our own empty-state message is shown instead (NiiVue 0.69 option, default "loading ...")
    crosshairColor: [0.56, 0.76, 0.68, 0.7],
    show3Dcrosshair: true,
    multiplanarLayout: MULTIPLANAR_TYPE.GRID,
  });

  await nv.attachToCanvas(el("glCanvas"));
  nv.setSliceType(SLICE_TYPE.MULTIPLANAR);
  nv.setInterpolation(false);

  nv.onLocationChange = (loc) => {
    if (!loc || !loc.vox || !loc.mm) return;
    const v = loc.vox.map((n) => Math.round(n));
    const m = loc.mm.slice(0, 3).map((n) => n.toFixed(1));
    const ctVal = loc.values && loc.values[0] ? Math.round(loc.values[0].value) : "—";
    el("locCoords").textContent = `${v.join(" · ")}  ·  ${ctVal} HU`;

    const spotLabel = loc.values && loc.values[2] ? Math.round(loc.values[2].value) : 0;
    const spot = state.findings && state.visibleSpots.includes(spotLabel) ? state.findings.items[spotLabel - 1] : null;
    if (spot) {
      el("locOrgan").textContent = `Marked spot: ${spot.name} (report ${spot.ids.join(", ")})`;
    } else if (loc.values && loc.values[1]) {
      const labelId = Math.round(loc.values[1].value);
      const organKey = state.labelToKey[labelId];
      if (organKey) {
        el("locOrgan").textContent = `Organ: ${formatOrganName(organKey)} (label ${labelId})`;
      } else if (labelId > 0) {
        el("locOrgan").textContent = `Mask label ${labelId}`;
      } else {
        el("locOrgan").textContent = "Background / unlabeled";
      }
    }
  };

  state.nv = nv;
}

function applyHUWindow(presetKey) {
  const nv = state.nv;
  if (!nv || !nv.volumes || nv.volumes.length === 0) return;
  const [minHU, maxHU] = HU_WINDOWS[presetKey] || HU_WINDOWS.soft;
  nv.volumes[0].cal_min = minHU;
  nv.volumes[0].cal_max = maxHU;
  nv.updateGLVolume();
}

function buildMaskColormap(selectedLabelId = null) {
  // null = all organs; a number = one organ; an array = these organs
  const chosen = selectedLabelId === null ? null : new Set([].concat(selectedLabelId));
  const ids = Object.values(state.organs)
    .map((o) => Number(o.label_id))
    .filter((id) => Number.isFinite(id) && id > 0)
    .sort((a, b) => a - b);

  const R = [0], G = [0], B = [0], A = [0], I = [0], labels = ["background"];
  for (const id of ids) {
    const [r, g, b] = colorForLabel(id);
    const isSelected = chosen === null || chosen.has(id);
    R.push(r);
    G.push(g);
    B.push(b);
    A.push(isSelected ? 255 : 0);
    I.push(id);
    labels.push(state.labelToKey[id] || `label_${id}`);
  }
  return { R, G, B, A, I, labels };
}

function applyMaskColormap(selectedLabelId = null) {
  const nv = state.nv;
  if (!nv || !nv.volumes || nv.volumes.length < 2) return;
  const segVol = nv.volumes[1];
  if (Object.keys(state.organs).length > 0) {
    // Mark the mask as a NIfTI label volume (intent 1002) so NiiVue 0.69 uses its atlas shader,
    // which keeps label 0 transparent. Our seg.nii.gz has intent 0, and the generic shader rounds
    // value 0 up to 2/256 of the LUT, which blends in label 1 (red) and tints the whole volume.
    segVol.hdr.intent_code = 1002;
    segVol.setColormapLabel(buildMaskColormap(selectedLabelId));
  }
  nv.setOpacity(1, state.maskOpacity);
  nv.updateGLVolume();
}

// ---- Findings: spots VoxTell marked (findings.nii.gz = 3rd volume, label = plan item index + 1).
// Hidden by default; shown only for the organs an answer is about.
function spotColour(label) {
  // colours follow the spots shown now: the first one is red, the next yellow, ... (never lost on the organ colour)
  const order = state.visibleSpots.length ? state.visibleSpots : state.findings.items.filter((it) => it.label).map((it) => it.label);
  const i = Math.max(0, order.indexOf(label)) % SPOT_PALETTE.length;
  return [SPOT_PALETTE[i], SPOT_NAMES[i]];
}

function applyFindingsColormap(labels = []) {
  state.visibleSpots = labels;
  const nv = state.nv;
  if (!nv || !nv.volumes || nv.volumes.length < 3 || !state.findings) return;
  const shown = state.findings.items.filter((it) => it.label).map((it) => it.label).sort((a, b) => a - b);
  const R = [0], G = [0], B = [0], A = [0], I = [0], names = ["background"];
  for (const lab of shown) {
    const [[r, g, b]] = spotColour(lab);
    R.push(r); G.push(g); B.push(b); I.push(lab);
    A.push(labels.includes(lab) ? 255 : 0);
    names.push(state.findings.items[lab - 1].name);
  }
  const vol = nv.volumes[2];
  vol.hdr.intent_code = 1002; // label volume: value 0 stays transparent (see applyMaskColormap)
  vol.setColormapLabel({ R, G, B, A, I, labels: names });
  nv.setOpacity(2, 0.9);
  nv.updateGLVolume();
}

function jumpToMM(mm, zoom = 1.8) {
  if (!mm || !state.nv) return;
  state.nv.scene.crosshairPos = state.nv.mm2frac(mm);
  // NiiVue 0.69: pan2Dxyzmm is an OFFSET; a 2D tile shows (volumeExtentMM - pan) / zoom.
  // To centre point p: pan = C - zoom * p, with C = volume centre in mm.
  const c = state.nv.frac2mm([0.5, 0.5, 0.5]);
  state.nv.setPan2Dxyzmm([c[0] - zoom * mm[0], c[1] - zoom * mm[1], c[2] - zoom * mm[2], zoom]);
  state.nv.drawScene();
}

function voxToMM(vox) {
  const ct = state.nv && state.nv.volumes[0];
  return ct ? Array.from(ct.vox2mm(vox, ct.matRAS)) : null;
}

function computeCentroidMMFromSeg(labelId) {
  const nv = state.nv;
  if (!nv || !nv.volumes || nv.volumes.length < 2) return null;
  const seg = nv.volumes[1];
  if (!seg.img || !seg.dims || !seg.matRAS) return null;

  const nx = seg.dims[1], ny = seg.dims[2], nz = seg.dims[3];
  const img = seg.img;
  let sx = 0, sy = 0, sz = 0, count = 0;

  // Stride by 2 voxels for an instant browser-side preview before organs.json exists
  for (let z = 0; z < nz; z += 1) {
    const zOff = z * nx * ny;
    for (let y = 0; y < ny; y += 2) {
      const yzOff = zOff + y * nx;
      for (let x = 0; x < nx; x += 2) {
        if (img[yzOff + x] === labelId) {
          sx += x;
          sy += y;
          sz += z;
          count += 1;
        }
      }
    }
  }
  if (count === 0) return null;
  const vox = [sx / count, sy / count, sz / count];
  return Array.from(seg.vox2mm(vox, seg.matRAS));
}

function focusOrgan(organKey) {
  focusOrgans([organKey]);
}

// "Right lung" instead of listing its three lobes; other organs by name.
function organGroupName(keys) {
  const lobes = (side) => keys.filter((k) => k.startsWith("lung_") && k.endsWith(side));
  const out = [];
  const r = lobes("right"), l = lobes("left");
  if (r.length && l.length) out.push(r.length === 3 && l.length === 2 ? "both lungs" : [...r, ...l].map(formatOrganName).join(", "));
  else if (r.length) out.push(r.length === 3 ? "right lung" : r.map(formatOrganName).join(", "));
  else if (l.length) out.push(l.length === 2 ? "left lung" : l.map(formatOrganName).join(", "));
  out.push(...keys.filter((k) => !k.startsWith("lung_")).map(formatOrganName));
  return out.join(", ");
}

// Show these organs (e.g. both kidneys for "Are my kidneys okay?") and the spots VoxTell marked in them.
function focusOrgans(organKeys) {
  const keys = organKeys.filter((k) => state.organs[k]);
  if (keys.length === 0) {
    showNotFound(`"${organKeys[0]}" is not present in this scan's organ segmentation.`);
    return;
  }
  if (state.activeRegion !== keys[0]) state.regionChanged = true;
  state.activeRegion = keys[0];
  applyMaskColormap(keys.map((k) => Number(state.organs[k].label_id)));

  const items = state.findings ? state.findings.items.filter((it) => (it.organs || []).some((k) => keys.includes(k))) : [];
  const spots = items.filter((it) => it.label);
  applyFindingsColormap(spots.map((it) => it.label));
  const names = organGroupName(keys);
  // one line per finding: what it is, where in the report, its colour, or that it could not be marked
  const line = (it) => {
    const size = it.size_mm ? `, about ${Math.round(it.size_mm)} mm` : "";
    const where = `${it.name} (report ${it.ids.join(", ")}${size})`;
    return it.label ? `● ${spotColour(it.label)[1]}: ${where}` : `○ ${where}: ${NOT_MARKED}`;
  };
  const notes = [...spots, ...items.filter((it) => it.kind === "focal" && !it.label)].map(line);

  if (spots.length) {
    const big = spots.reduce((a, b) => ((b.ml || 0) > (a.ml || 0) ? b : a));
    jumpToMM(voxToMM(big.centre_vox));
    state.nv.setOpacity(1, state.maskOpacity * 0.4); // organ faint, so the spot is not mixed with the organ colour
    showFocusBanner(`Showing: ${names}\n${notes.join("\n")}\nSpots are placed by a computer program and can be wrong.`);
    return;
  }
  const entry = state.organs[keys[0]];
  const mm = entry.centroid_mm || computeCentroidMMFromSeg(entry.label_id);
  if (!mm || !state.nv) {
    showNotFound(`"${formatOrganName(keys[0])}" was not found in the mask volume.`);
    return;
  }
  jumpToMM(mm);
  showFocusBanner(`Showing: ${names} (whole organ, not the exact spot)` + (notes.length ? `\n${notes.join("\n")}` : ""),
    notes.length > 0);
}

// Back to the first view: all organs coloured, no spots.
function clearOrganFocus() {
  state.activeRegion = null;
  state.regionChanged = false;
  applyMaskColormap(null);
  applyFindingsColormap([]);
  if (state.nv) {
    state.nv.setPan2Dxyzmm([0, 0, 0, 1.0]);
    state.nv.drawScene();
  }
  showFocusBanner("");
}

function showNotFound(reason) {
  state.activeRegion = null;
  state.regionChanged = false;
  applyMaskColormap(null);
  applyFindingsColormap([]);
  showFocusBanner(`Not located: ${reason}`, true);
}

// Plain-language summary of the whole report (GET /api/sessions/{id}/summary, cached in summary.json).
// One short paragraph; the line under it lists the report sentences with findings (hover shows them).
let summaryRequest = 0; // ignore late replies after the user switched sessions

function setSummaryMessage(text, meta = "—") {
  summaryRequest += 1;
  el("summaryMeta").textContent = meta;
  const p = document.createElement("p");
  p.className = "muted-small";
  p.textContent = text;
  el("summaryBody").replaceChildren(p);
}

async function loadSummary(sessionId) {
  setSummaryMessage("Summarizing your report… (the first time also loads the local model)", "Working…");
  const req = summaryRequest;
  try {
    const resp = await fetch(`/api/sessions/${sessionId}/summary`);
    if (req !== summaryRequest) return;
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    const data = await resp.json();
    if (req !== summaryRequest) return;
    if (!data.text) {
      setSummaryMessage("Could not make a summary for this report. You can still read the full report below.");
      return;
    }
    const para = document.createElement("p");
    para.className = "summary-text";
    para.textContent = data.text;
    const ids = document.createElement("div");
    ids.className = "summary-ids";
    const findingIds = data.notable_ids || [];
    ids.textContent = findingIds.length ? `Findings from report sentences ${findingIds.join(", ")} (hover to read)` : "";
    ids.title = (data.quotes || []).map((q) => `[${q.id}] ${q.text}`).join("\n");
    el("summaryBody").replaceChildren(para, ids);
    const s = data.stats || {};
    el("summaryMeta").textContent = data.cached ? "MedGemma · saved" : `MedGemma · ${s.latency_s ?? "?"} s`;
  } catch (err) {
    if (req === summaryRequest) setSummaryMessage(`Summary unavailable: ${err.message}`);
  }
}

function renderReport(reportData, metaLabel = "") {
  const body = el("reportBody");
  el("reportMeta").textContent = metaLabel || "Loaded";
  body.innerHTML = "";

  if (!reportData) {
    body.innerHTML = '<p class="muted-small">No report loaded.</p>';
    return;
  }

  if (typeof reportData === "string") {
    const p = document.createElement("p");
    p.className = "report-text";
    p.textContent = reportData;
    body.appendChild(p);
    return;
  }

  // Section-tagged sentence list from report_sentences.json
  if (Array.isArray(reportData)) {
    let lastSec = null;
    for (const item of reportData) {
      if (item.section !== lastSec) {
        lastSec = item.section;
        const h = document.createElement("div");
        h.className = "report-section-title";
        h.textContent = lastSec;
        body.appendChild(h);
      }
      const p = document.createElement("p");
      p.className = "report-text";
      p.innerHTML = `<strong>[${item.id}]</strong> `;
      p.appendChild(document.createTextNode(item.text));
      body.appendChild(p);
    }
    return;
  }

  // Structured sections { chest, abdomen, pelvis }
  for (const [sec, text] of Object.entries(reportData)) {
    if (!text || !String(text).trim()) continue;
    const h = document.createElement("div");
    h.className = "report-section-title";
    h.textContent = sec;
    const p = document.createElement("p");
    p.className = "report-text";
    p.textContent = text;
    body.appendChild(h);
    body.appendChild(p);
  }
}

function setOrgansMap(organsObj) {
  state.organs = organsObj || {};
  state.labelToKey = {};
  for (const [k, v] of Object.entries(state.organs)) {
    if (v && v.label_id !== undefined) state.labelToKey[Number(v.label_id)] = k;
  }
}

// Demo button: always process AMOS 0155 from scratch (the server deletes the earlier amos_0155 session first).
function loadDemoAmos0155() {
  return runPipelineLive("AMOS 0155", () => fetch("/api/demo/amos_0155/process", { method: "POST" }));
}

async function loadSession(sessionId) {
  if (!sessionId) return;
  showFocusBanner(`Loading session ${sessionId}...`);
  el("viewerEmpty").classList.add("hidden");

  try {
    const [orgResp, repResp, stResp, fResp] = await Promise.all([
      fetch(`/api/sessions/${sessionId}/organs`),
      fetch(`/api/sessions/${sessionId}/report`),
      fetch(`/api/sessions/${sessionId}/status`),
      fetch(`/api/sessions/${sessionId}/findings`),
    ]);

    const organs = orgResp.ok ? await orgResp.json() : {};
    const report = repResp.ok ? await repResp.json() : null;
    const status = stResp.ok ? await stResp.json() : {};

    const findings = fResp.ok ? await fResp.json() : {};
    state.sessionId = sessionId;
    state.activeRegion = null;
    state.regionChanged = false;
    // older sessions have no findings: then the viewer works as before (all organs, no cards)
    state.findings = status.has_seg && status.has_findings && findings.cards ? findings : null;
    setOrgansMap(organs);
    renderReport(report ? (report.sentences || report.sections || report.text || report) : null, sessionId);
    setSuggestions(report ? suggestionsFor(findings) : []);

    const [minHU, maxHU] = HU_WINDOWS[el("windowPreset").value] || HU_WINDOWS.soft;
    const vols = [
      {
        url: `/api/sessions/${sessionId}/ct`,
        name: `${sessionId}_ct.nii.gz`,
        colormap: "gray",
        cal_min: minHU,
        cal_max: maxHU,
        trustCalMinMax: false,
      },
    ];
    if (status.has_seg) {
      vols.push({
        url: `/api/sessions/${sessionId}/seg`,
        name: `${sessionId}_seg.nii.gz`,
        opacity: state.maskOpacity,
      });
    }
    if (state.findings) {
      vols.push({ url: `/api/sessions/${sessionId}/findings_mask`, name: `${sessionId}_findings.nii.gz`, opacity: 0.9 });
    }
    await state.nv.loadVolumes(vols);
    if (status.has_seg) applyMaskColormap(null);
    applyFindingsColormap([]); // nothing from VoxTell until a question is answered
    showFocusBanner("");
    if (report && report.sentences) loadSummary(sessionId);
    else setSummaryMessage("This session has no report sentences to summarize.");
  } catch (err) {
    showFocusBanner(`Session load error: ${err.message}`, true);
  }
}

// ---- New scan: upload CT + report, run the pipeline on this Mac, show each stage live ----
const PIPELINE_STEPS = [
  ["upload", "Upload files", "CT and report copied to the local server"],
  ["preprocess", "Check & orient the CT", "validate the scan, convert to RAS, store as int16"],
  ["segment", "Find the organs", "TotalSegmentator (fast, 3 mm) on the Apple GPU, separate process"],
  ["organ_index", "Build the organ index", "size, bounding box and centre of every organ"],
  ["report", "Read the report", "findings split into sentences (C1…, A1…, P1…); impression kept apart"],
  ["findings", "Mark the findings", "VoxTell looks near each organ for the spots in the report; unsure marks are dropped"],
  ["ready", "Open in the viewer", "then MedGemma writes the summary"],
];

function renderPipeline(status, uploadS, startedAt) {
  const order = PIPELINE_STEPS.map((s) => s[0]);
  const stage = status.stage === "starting" ? "preprocess" : status.stage;
  const activeIdx = stage === "error" ? -1 : order.indexOf(stage);
  const done = { upload: uploadS, ...(status.done_s || {}) };
  const list = el("pipelineSteps");
  list.replaceChildren();
  PIPELINE_STEPS.forEach(([key, label, detail], i) => {
    const li = document.createElement("li");
    const isDone = key in done && done[key] !== null && done[key] !== undefined;
    const isActive = !isDone && i === activeIdx && stage !== "ready";
    const failed = stage === "error" && !isDone && i === order.findIndex((k) => !(k in done));
    li.className = failed ? "failed" : isDone || (key === "ready" && stage === "ready") ? "done" : isActive ? "active" : "";
    const icon = document.createElement("span");
    icon.className = "icon";
    icon.textContent = failed ? "!" : li.className === "done" ? "✓" : isActive ? "●" : "○";
    const text = document.createElement("span");
    text.textContent = label;
    const sub = document.createElement("span");
    sub.className = "detail";
    sub.textContent = key === "organ_index" && status.num_organs ? `${status.num_organs} structures found` :
      key === "segment" && status.segment_peak_rss_gb ? `${detail} · peak memory ${status.segment_peak_rss_gb} GB` : detail;
    text.appendChild(sub);
    const secs = document.createElement("span");
    secs.className = "secs";
    secs.textContent = isDone ? `${Number(done[key]).toFixed(1)} s` : isActive ? `${Number(status.stage_running_s || 0).toFixed(1)} s…` : "";
    li.append(icon, text, secs);
    list.appendChild(li);
  });
  el("pipelineTotal").textContent = `${((performance.now() - startedAt) / 1000).toFixed(1)} s`;
}

function pipelineMessage(text, isWarn = false) {
  const note = el("pipelineNote");
  note.textContent = text;
  note.classList.toggle("warn", isWarn);
  el("pipelineCloseBtn").classList.toggle("hidden", !isWarn);
}

// Empty the right side, so nothing from the previous scan is shown next to the new one.
function clearSessionView() {
  state.sessionId = null;
  state.activeRegion = null;
  state.regionChanged = false;
  state.findings = null;
  setOrgansMap({});
  setSuggestions([]);
  renderReport(null, "");
  setSummaryMessage("The summary appears when the scan is ready.");
  el("chatMessages").replaceChildren();
}

async function uploadAndProcess() {
  const ctFile = el("ctFileInput").files[0];
  const reportFile = el("reportFileInput").files[0];
  if (!ctFile || !reportFile) {
    showFocusBanner("Please choose both a CT file (.nii.gz) and its report.", true);
    return;
  }
  const form = new FormData();
  form.append("ct", ctFile);
  form.append("report", reportFile);
  await runPipelineLive(ctFile.name, () => fetch("/api/sessions", { method: "POST", body: form }));
}

// start(): the request that starts the pipeline on the server. Then poll its status and open the finished session.
async function runPipelineLive(name, start) {
  el("uploadDrawer").classList.add("hidden");
  el("viewerEmpty").classList.add("hidden");
  showFocusBanner("");
  el("pipelinePanel").classList.remove("hidden");
  el("pipelineTitle").textContent = `Processing ${name}`;
  pipelineMessage("Runs entirely on this Mac. Nothing is uploaded to the internet.");
  const startedAt = performance.now();
  renderPipeline({ stage: "upload" }, null, startedAt);
  el("processBtn").disabled = true;
  el("loadDemoBtn").disabled = true;

  try {
    const resp = await start();
    const created = await resp.json();
    if (!resp.ok) throw new Error(created.detail || `HTTP ${resp.status}`);
    const sid = created.session_id;
    clearSessionView();
    el("pipelineTitle").textContent = `Processing ${name} → session ${sid}`;

    while (true) {
      const st = await fetch(`/api/sessions/${sid}/status`).then((r) => r.json());
      renderPipeline(st, created.upload_s, startedAt);
      if (st.stage === "error") throw new Error(st.error || "pipeline failed");
      if (st.stage === "ready") break;
      await new Promise((res) => setTimeout(res, 700));
    }
    const total = ((performance.now() - startedAt) / 1000).toFixed(1);
    pipelineMessage(`Done in ${total} s on this Mac. Opening the scan…`);
    await refreshBackendAndSessions();
    el("sessionSelect").value = sid;
    await new Promise((res) => setTimeout(res, 1200));
    el("pipelinePanel").classList.add("hidden");
    await loadSession(sid);
    appendMessage("system", `Your scan is ready (${total} s). Ask anything about your report below.`);
  } catch (err) {
    pipelineMessage(`Processing failed: ${err.message}`, true);
  } finally {
    el("processBtn").disabled = false;
    el("loadDemoBtn").disabled = false;
  }
}

async function refreshBackendAndSessions() {
  const badge = el("backendBadge");
  try {
    const resp = await fetch("/api/sessions");
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    const data = await resp.json();
    badge.textContent = "Ready";
    badge.className = "badge badge-ok";

    const select = el("sessionSelect");
    select.innerHTML = "";
    const sessions = data.sessions || [];
    if (sessions.length === 0) {
      select.innerHTML = '<option value="">No saved scans yet</option>';
    } else {
      select.innerHTML = '<option value="">Open a saved scan…</option>';
      for (const s of sessions) {
        const opt = document.createElement("option");
        opt.value = s.id;
        opt.textContent = s.stage && s.stage !== "ready" ? `${s.id} (${s.stage})` : s.id;
        select.appendChild(opt);
      }
    }
  } catch {
    badge.textContent = "Server offline";
    badge.className = "badge badge-warn";
  }
}

function appendAnswer(turn) {
  // Built with textContent only: model output is never inserted as HTML.
  const a = turn.answer;
  const div = appendMessage("assistant", a.answer);
  const add = (cls, text) => {
    const d = document.createElement("div");
    d.className = cls;
    d.textContent = text;
    div.appendChild(d);
    return d;
  };
  const quotes = turn.evidence_quotes || [];
  if (quotes.length) {
    // sources stay closed until the user opens them
    const det = document.createElement("details");
    det.className = "msg-sources";
    const sum = document.createElement("summary");
    sum.textContent = `Sources from your report (${quotes.length})`;
    det.appendChild(sum);
    for (const q of quotes) {
      const d = document.createElement("div");
      d.className = "msg-evidence";
      d.textContent = `[${q.id}] "${q.text}"`;
      det.appendChild(d);
    }
    div.appendChild(det);
  }
  if (a.uncertainty_note) add("msg-note", a.uncertainty_note);
  if ((turn.banned_phrases || []).length) add("msg-note warn", `Safety check flagged: ${turn.banned_phrases.join(", ")}`);
  const s = turn.stats || {};
  if (s.model_call === false) return;
  const meta = add("msg-meta", `MedGemma · ${s.latency_s} s · on this Mac`);
  meta.title = `${s.generation_tokens} tokens at ${s.generation_tps} tok/s · ${s.mlx_peak_gb} GB · network calls: ${s.network_calls}` +
    (s.attempts > 1 ? ` · ${s.attempts} attempts` : "");
}

// Example questions under the chat, made from what this report talks about; one click asks it.
function setSuggestions(questions) {
  const box = el("chatSuggestions");
  box.replaceChildren();
  for (const q of questions) {
    const b = document.createElement("button");
    b.type = "button";
    b.className = "suggestion";
    b.textContent = q;
    b.addEventListener("click", () => {
      el("chatInput").value = q;
      el("chatForm").requestSubmit();
    });
    box.appendChild(b);
  }
}

function suggestionsFor(findings) {
  const qs = ["What is the most important thing in my report?"];
  const seen = new Set();
  for (const it of (findings && findings.items) || []) {
    if (it.kind === "text" || !(it.organs || []).length) continue;
    const k = it.organs[0];
    const name = k.startsWith("lung_") ? "lungs" : k.startsWith("kidney") ? "kidneys" : formatOrganName(k).toLowerCase();
    if (seen.has(name)) continue;
    seen.add(name);
    qs.push(name.endsWith("s") ? `Are my ${name} okay?` : `What does my report say about my ${name}?`);
    if (qs.length >= 4) break;
  }
  return qs;
}

async function handleChatSubmit(ev) {
  ev.preventDefault();
  const input = el("chatInput");
  const question = input.value.trim();
  if (!question) return;
  input.value = "";

  appendMessage("user", question);
  state.regionChanged = false;

  if (!state.sessionId || state.sessionId === "local_file") {
    appendMessage("system", "Open a scan first: choose a saved scan at the top, or try the demo scan.");
    return;
  }

  const btn = el("chatForm").querySelector("button");
  btn.disabled = true;
  setSuggestions([]);
  const pending = document.createElement("div");
  pending.className = "msg msg-assistant thinking";
  pending.title = "MedGemma is reading your report (the first question also loads the model)";
  pending.append(document.createElement("span"), document.createElement("span"), document.createElement("span"));
  el("chatMessages").appendChild(pending);
  el("chatMessages").scrollTop = el("chatMessages").scrollHeight;
  try {
    const resp = await fetch(`/api/sessions/${state.sessionId}/chat`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question, active_region: state.activeRegion }),
    });
    if (!resp.ok) throw new Error(`Chat API HTTP ${resp.status}: ${await resp.text()}`);
    const turn = await resp.json();
    pending.remove();
    appendAnswer(turn);
    const act = turn.ui_action || {};
    if (act.type === "focus_organ" && act.organ_key) focusOrgans(act.organ_keys || [act.organ_key]);
    else if (act.type === "not_found") showNotFound(act.reason || "Not segmented in this scan.");
  } catch (err) {
    pending.remove();
    appendMessage("system", `Sorry, the answer could not be made (${err.message}). Please try again.`);
  } finally {
    btn.disabled = false;
  }
}

function bindEvents() {
  el("loadDemoBtn").addEventListener("click", loadDemoAmos0155);
  el("openUploadBtn").addEventListener("click", () => el("uploadDrawer").classList.toggle("hidden"));
  el("closeUploadBtn").addEventListener("click", () => el("uploadDrawer").classList.add("hidden"));
  el("processBtn").addEventListener("click", uploadAndProcess);
  el("pipelineCloseBtn").addEventListener("click", () => el("pipelinePanel").classList.add("hidden"));
  el("chatForm").addEventListener("submit", handleChatSubmit);

  el("sessionSelect").addEventListener("change", (e) => {
    if (e.target.value) loadSession(e.target.value);
  });

  el("windowPreset").addEventListener("change", (e) => applyHUWindow(e.target.value));

  el("maskOpacity").addEventListener("input", (e) => {
    state.maskOpacity = parseFloat(e.target.value);
    if (state.nv && state.nv.volumes && state.nv.volumes.length > 1) {
      state.nv.setOpacity(1, state.maskOpacity);
      state.nv.updateGLVolume();
    }
  });

  el("resetViewBtn").addEventListener("click", clearOrganFocus); // all organs again, no spots, no zoom

  document.querySelectorAll("[data-slice]").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll("[data-slice]").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      const mode = btn.dataset.slice;
      const map = {
        multiplanar: SLICE_TYPE.MULTIPLANAR,
        axial: SLICE_TYPE.AXIAL,
        coronal: SLICE_TYPE.CORONAL,
        sagittal: SLICE_TYPE.SAGITTAL,
        render: SLICE_TYPE.RENDER,
      };
      if (state.nv) state.nv.setSliceType(map[mode]);
    });
  });
}

(async function boot() {
  bindEvents();
  await initViewer();
  await refreshBackendAndSessions();
})();
