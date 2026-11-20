/* Talk to Your CT — Plain JS + NiiVue (0.69.0) local viewer.
 * Verified NiiVue 0.69.0 APIs used here:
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
};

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

function updateRegionBadge() {
  const badge = el("regionRouteBadge");
  if (!state.activeRegion) {
    badge.textContent = "No region selected";
    badge.className = "badge badge-info";
    return;
  }
  const name = formatOrganName(state.activeRegion);
  if (state.regionChanged) {
    badge.textContent = `Region: ${name} · next turn sends ROI slices`;
    badge.className = "badge badge-warn";
  } else {
    badge.textContent = `Region: ${name} · next turn text-only`;
    badge.className = "badge badge-ok";
  }
}

function setStageProgress(stagesDone = [], activeStage = null, note = "") {
  document.querySelectorAll("#stageSteps li").forEach((li) => {
    const s = li.dataset.stage;
    li.classList.remove("done", "active");
    if (stagesDone.includes(s)) li.classList.add("done");
    else if (s === activeStage) li.classList.add("active");
  });
  if (note) el("timingsLine").textContent = note;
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
}

async function initViewer() {
  const nv = new Niivue({
    isRadiologicalConvention: true,
    dragAndDropEnabled: true,
    backColor: [0.02, 0.05, 0.09, 1],
    crosshairColor: [0.0, 0.6, 0.9, 0.85],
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
    el("locCoords").textContent = `Voxel: (${v.join(", ")}) | mm: (${m.join(", ")}) | HU: ${ctVal}`;

    if (loc.values && loc.values[1]) {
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
  const ids = Object.values(state.organs)
    .map((o) => Number(o.label_id))
    .filter((id) => Number.isFinite(id) && id > 0)
    .sort((a, b) => a - b);

  const R = [0], G = [0], B = [0], A = [0], I = [0], labels = ["background"];
  for (const id of ids) {
    const [r, g, b] = colorForLabel(id);
    const isSelected = selectedLabelId === null || selectedLabelId === id;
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
    segVol.setColormapLabel(buildMaskColormap(selectedLabelId));
  }
  nv.setOpacity(1, state.maskOpacity);
  nv.updateGLVolume();
}

function computeCentroidMMFromSeg(labelId) {
  const nv = state.nv;
  if (!nv || !nv.volumes || nv.volumes.length < 2) return null;
  const seg = nv.volumes[1];
  if (!seg.img || !seg.dims || !seg.matRAS) return null;

  const nx = seg.dims[1], ny = seg.dims[2], nz = seg.dims[3];
  const img = seg.img;
  let sx = 0, sy = 0, sz = 0, count = 0;

  // Stride by 2 voxels for instant browser-side preview before P2 organs.json exists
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
  const entry = state.organs[organKey];
  if (!entry) {
    showNotFound(`"${organKey}" is not present in this scan's organ segmentation.`);
    return;
  }

  const prevRegion = state.activeRegion;
  state.activeRegion = organKey;
  if (prevRegion !== organKey) {
    state.regionChanged = true;
  }
  updateRegionBadge();
  renderOrganChips();

  applyMaskColormap(entry.label_id);

  const mm = entry.centroid_mm || computeCentroidMMFromSeg(entry.label_id);
  if (mm && state.nv) {
    const frac = state.nv.mm2frac(mm);
    state.nv.scene.crosshairPos = frac;
    state.nv.setPan2Dxyzmm([mm[0], mm[1], mm[2], 1.8]);
    state.nv.drawScene();
    showFocusBanner(`Focused: ${formatOrganName(organKey)} (whole organ shown, not exact lesion)`);
  } else {
    showNotFound(`"${formatOrganName(organKey)}" was not found in the mask volume.`);
  }
}

function clearOrganFocus() {
  state.activeRegion = null;
  state.regionChanged = false;
  updateRegionBadge();
  renderOrganChips();
  applyMaskColormap(null);
  if (state.nv) {
    state.nv.setPan2Dxyzmm([0, 0, 0, 1.0]);
    state.nv.drawScene();
  }
  showFocusBanner("");
}

function showNotFound(reason) {
  state.activeRegion = null;
  state.regionChanged = false;
  updateRegionBadge();
  renderOrganChips();
  applyMaskColormap(null);
  showFocusBanner(`Not located: ${reason}`, true);
}

function renderOrganChips() {
  const container = el("organChips");
  container.innerHTML = "";
  const keys = Object.keys(state.organs);
  if (keys.length === 0) {
    container.innerHTML = '<span class="muted-small">No organ map loaded.</span>';
    return;
  }
  for (const key of keys) {
    const o = state.organs[key];
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "organ-chip" + (state.activeRegion === key ? " active" : "");
    const [r, g, b] = colorForLabel(o.label_id);
    btn.innerHTML = `<span class="organ-swatch" style="background:rgb(${r},${g},${b})"></span>${formatOrganName(key)}`;
    btn.addEventListener("click", () => focusOrgan(key));
    container.appendChild(btn);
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
  renderOrganChips();
}

async function loadDemoAmos0155() {
  showFocusBanner("Loading AMOS 0155 CT + 15-organ AMOS2 mask...");
  el("viewerEmpty").classList.add("hidden");

  try {
    const metaResp = await fetch("/api/demo/amos_0155/meta");
    if (!metaResp.ok) throw new Error(`Demo metadata HTTP ${metaResp.status}`);
    const meta = await metaResp.json();

    state.sessionId = "demo_amos_0155";
    state.activeRegion = null;
    state.regionChanged = false;
    setOrgansMap(meta.organs);
    renderReport(meta.report_sections, "AMOS 0155 (Chest / Abdomen / Pelvis)");

    const [minHU, maxHU] = HU_WINDOWS[el("windowPreset").value] || HU_WINDOWS.soft;
    await state.nv.loadVolumes([
      {
        url: "/api/demo/amos_0155/ct",
        name: "amos_0155.nii.gz",
        colormap: "gray",
        cal_min: minHU,
        cal_max: maxHU,
        trustCalMinMax: false,
      },
      {
        url: "/api/demo/amos_0155/seg",
        name: "amos_0155_seg.nii.gz",
        opacity: state.maskOpacity,
      },
    ]);

    applyMaskColormap(null);
    updateRegionBadge();
    setStageProgress(
      ["preprocess", "segment", "report", "ready"],
      null,
      "Demo preview: AMOS 0155 (512×512×131) + AMOS2 15-organ labels. Scroll any view or click an organ chip."
    );
    showFocusBanner("");
    appendMessage(
      "system",
      "Loaded AMOS 0155 demo. Scroll all 3 axes, click any organ chip to isolate & zoom, or inspect voxels under the crosshair."
    );
  } catch (err) {
    showFocusBanner(`Failed to load demo: ${err.message}`, true);
  }
}

async function loadSession(sessionId) {
  if (!sessionId) return;
  showFocusBanner(`Loading session ${sessionId}...`);
  el("viewerEmpty").classList.add("hidden");

  try {
    const [orgResp, repResp, stResp] = await Promise.all([
      fetch(`/api/sessions/${sessionId}/organs`),
      fetch(`/api/sessions/${sessionId}/report`),
      fetch(`/api/sessions/${sessionId}/status`),
    ]);

    const organs = orgResp.ok ? await orgResp.json() : {};
    const report = repResp.ok ? await repResp.json() : null;
    const status = stResp.ok ? await stResp.json() : {};

    state.sessionId = sessionId;
    state.activeRegion = null;
    state.regionChanged = false;
    setOrgansMap(organs);
    renderReport(report ? (report.sentences || report.sections || report.text || report) : null, sessionId);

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
    await state.nv.loadVolumes(vols);
    if (status.has_seg) applyMaskColormap(null);
    updateRegionBadge();
    setStageProgress(status.completed_stages || ["ready"], null, status.summary || `Session ${sessionId} loaded.`);
    showFocusBanner("");
  } catch (err) {
    showFocusBanner(`Session load error: ${err.message}`, true);
  }
}

async function loadLocalFiles() {
  const ctFile = el("ctFileInput").files[0];
  const segFile = el("segFileInput").files[0];
  const reportFile = el("reportFileInput").files[0];

  if (!ctFile) {
    showFocusBanner("Please choose a CT .nii / .nii.gz file first.", true);
    return;
  }

  el("viewerEmpty").classList.add("hidden");
  showFocusBanner(`Loading local file ${ctFile.name}...`);

  try {
    const [minHU, maxHU] = HU_WINDOWS[el("windowPreset").value] || HU_WINDOWS.soft;
    state.nv.volumes = [];
    const ctVol = await NVImage.loadFromFile({
      file: ctFile,
      name: ctFile.name,
      colormap: "gray",
      cal_min: minHU,
      cal_max: maxHU,
      trustCalMinMax: false,
    });
    state.nv.addVolume(ctVol);

    if (segFile) {
      const segVol = await NVImage.loadFromFile({
        file: segFile,
        name: segFile.name,
        opacity: state.maskOpacity,
      });
      state.nv.addVolume(segVol);
    }

    if (reportFile) {
      const txt = await reportFile.text();
      renderReport(txt, reportFile.name);
    }

    state.sessionId = "local_file";
    state.activeRegion = null;
    state.regionChanged = false;
    setOrgansMap({});
    updateRegionBadge();
    state.nv.updateGLVolume();
    setStageProgress(["ready"], null, `Local browser preview: ${ctFile.name}`);
    showFocusBanner("");
    el("uploadDrawer").classList.add("hidden");
  } catch (err) {
    showFocusBanner(`Could not read local file: ${err.message}`, true);
  }
}

async function refreshBackendAndSessions() {
  const badge = el("backendBadge");
  try {
    const resp = await fetch("/api/sessions");
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    const data = await resp.json();
    badge.textContent = "Local Server Online";
    badge.className = "badge badge-ok";

    const select = el("sessionSelect");
    select.innerHTML = "";
    const sessions = data.sessions || [];
    if (sessions.length === 0) {
      select.innerHTML = '<option value="">No saved sessions yet (P1+)</option>';
    } else {
      select.innerHTML = '<option value="">Select saved session...</option>';
      for (const s of sessions) {
        const opt = document.createElement("option");
        opt.value = s.id;
        opt.textContent = `${s.id} (${s.stage || "ready"})`;
        select.appendChild(opt);
      }
    }
  } catch {
    badge.textContent = "Offline Preview";
    badge.className = "badge badge-warn";
  }
}

async function handleChatSubmit(ev) {
  ev.preventDefault();
  const input = el("chatInput");
  const question = input.value.trim();
  if (!question) return;
  input.value = "";

  const willSendImages = Boolean(state.activeRegion && state.regionChanged);
  const routeNote = state.activeRegion
    ? (willSendImages
      ? `Route: Vision + Text (region changed → ${formatOrganName(state.activeRegion)})`
      : `Route: Text-only (same region → ${formatOrganName(state.activeRegion)})`)
    : "Route: Text-only (no region selected)";

  appendMessage("user", question, routeNote);

  // Consume regionChanged flag once the turn is sent on that region
  state.regionChanged = false;
  updateRegionBadge();

  if (!state.sessionId || state.sessionId === "local_file" || state.sessionId === "demo_amos_0155") {
    appendMessage(
      "assistant",
      "MedGemma chat backend is not wired yet (coming in Phase 3 & Phase 4). The viewer and region-change routing state are already active — notice how the next question on the same organ switches to text-only!",
      routeNote
    );
    return;
  }

  try {
    const resp = await fetch(`/api/sessions/${state.sessionId}/chat`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        question,
        active_region: state.activeRegion,
        include_roi_images: willSendImages,
      }),
    });
    if (!resp.ok) throw new Error(`Chat API HTTP ${resp.status}`);
    const data = await resp.json();
    appendMessage("assistant", data.answer || "(empty response)", routeNote);
    if (data.ui_action) {
      if (data.ui_action.type === "focus_organ" && data.ui_action.organ_key) {
        focusOrgan(data.ui_action.organ_key);
      } else if (data.ui_action.type === "not_found") {
        showNotFound(data.ui_action.reason || "Organ not segmented.");
      }
    }
  } catch (err) {
    appendMessage("system", `Chat request failed: ${err.message}`);
  }
}

function bindEvents() {
  el("loadDemoBtn").addEventListener("click", loadDemoAmos0155);
  el("openUploadBtn").addEventListener("click", () => el("uploadDrawer").classList.toggle("hidden"));
  el("closeUploadBtn").addEventListener("click", () => el("uploadDrawer").classList.add("hidden"));
  el("loadLocalBtn").addEventListener("click", loadLocalFiles);
  el("clearOrganBtn").addEventListener("click", clearOrganFocus);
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

  el("resetViewBtn").addEventListener("click", () => {
    if (!state.nv) return;
    state.nv.setPan2Dxyzmm([0, 0, 0, 1.0]);
    state.nv.drawScene();
  });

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
