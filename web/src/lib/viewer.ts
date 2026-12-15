// NiiVue 0.69 wrapper: the CT, the organ masks (TotalSegmentator) and the marked spots (VoxTell).
// Ported from frontend/app.js. NiiVue calls used, all checked in the 0.69 type declarations:
//   new Niivue(opts), attachToCanvas, cleanup, setSliceType, setInterpolation, setOpacity,
//   NVImage.loadFromUrl (takes an ArrayBuffer as url), addVolume, removeVolume, mediaUrlMap,
//   NVImage.setColormapLabel, updateGLVolume, mm2frac, frac2mm, NVImage.vox2mm, setPan2Dxyzmm, drawScene,
//   setCustomLayout / clearCustomLayout (a custom layout is drawn in every slice type, so single views clear it).
import { Niivue, NVImage, SLICE_TYPE, MULTIPLANAR_TYPE } from "@niivue/niivue";
import type { Findings, Organs } from "../api.ts";
import { colorForLabel, focusFor, organColourMap, spotColour, type ColourMode, type Focus } from "./focus.ts";

export type ViewMode = "multiplanar" | "axial" | "coronal" | "sagittal" | "render";
export type WindowPreset = "soft" | "abdomen" | "lung" | "bone";

export const WINDOWS: Record<WindowPreset, { label: string; range: [number, number] }> = {
  soft: { label: "Soft tissue", range: [-160, 240] }, // WL 40, WW 400
  abdomen: { label: "Abdomen", range: [-120, 240] }, // WL 60, WW 360
  lung: { label: "Lung", range: [-1000, 200] }, // WL -400, WW 1200; starts at air (-1000), else the 3D view is a grey box
  bone: { label: "Bone", range: [-500, 1300] }, // WL 400, WW 1800
};

const SLICE: Record<ViewMode, SLICE_TYPE> = {
  multiplanar: SLICE_TYPE.MULTIPLANAR,
  axial: SLICE_TYPE.AXIAL,
  coronal: SLICE_TYPE.CORONAL,
  sagittal: SLICE_TYPE.SAGITTAL,
  render: SLICE_TYPE.RENDER,
};

// "All" view for a wide screen: tall coronal and sagittal columns, axial and 3D stacked on the right.
// (NiiVue's 2x2 grid leaves wide black margins beside a tall chest-abdomen scan.)
const WIDE_LAYOUT: { sliceType: SLICE_TYPE; position: [number, number, number, number] }[] = [
  { sliceType: SLICE_TYPE.CORONAL, position: [0, 0, 0.4, 1] },
  { sliceType: SLICE_TYPE.SAGITTAL, position: [0.4, 0, 0.28, 1] },
  { sliceType: SLICE_TYPE.AXIAL, position: [0.68, 0, 0.32, 0.5] },
  { sliceType: SLICE_TYPE.RENDER, position: [0.68, 0.5, 0.32, 0.5] },
];

export type Hover = { hu: number | null; organ: string | null; spot: string | null };

// The few NVImage fields we touch (NiiVue's own type is wider and partly private).
type Vol = {
  hdr: { intent_code: number };
  img: ArrayLike<number>;
  dims: number[];
  matRAS: Float32Array;
  cal_min: number;
  cal_max: number;
  vox2mm: (xyz: number[], m: Float32Array) => ArrayLike<number>;
  setColormapLabel: (cm: unknown) => void;
};

// The volumes of one scan, downloaded and ready to show.
export type ScanVolumes = NVImage[];

type Loc = { values?: { value: number }[] };

export class CTViewer {
  nv = this.create();
  private ready: Promise<void> = Promise.resolve(); // the canvas can draw
  private mode: ViewMode = "multiplanar";
  organs: Organs = {};
  labelToKey: Record<number, string> = {};
  findings: Findings | null = null;
  shownSpots: number[] = [];
  maskOpacity = 0.45;
  // one colour per body group; ?colours=each or ?colours=gradient in the address for the others
  colourMode: ColourMode = ((typeof location !== "undefined" && new URLSearchParams(location.search).get("colours")) || "group") as ColourMode;
  onHover: (h: Hover) => void = () => {};

  private create(): Niivue {
    const nv = new Niivue({
      isRadiologicalConvention: true,
      dragAndDropEnabled: false,
      backColor: [0.031, 0.035, 0.039, 1],
      crosshairColor: [0.49, 0.89, 0.72, 0.55],
      show3Dcrosshair: true,
      loadingText: "",
      multiplanarLayout: MULTIPLANAR_TYPE.GRID,
      fontColor: [0.75, 0.78, 0.8, 1],
    });
    nv.onLocationChange = (l: unknown) => this.hover(l as Loc);
    return nv;
  }

  // Draws in a new canvas inside this box until the returned function is called. A canvas whose WebGL context
  // was released cannot be used again, so every attach makes its own canvas and its own Niivue.
  attach(box: HTMLElement): () => void {
    const canvas = document.createElement("canvas");
    box.append(canvas);
    const nv = (this.nv = this.create());
    const start = async () => {
      await nv.attachToCanvas(canvas);
      if (this.nv !== nv) return;
      this.setView(this.mode);
      nv.setInterpolation(false);
    };
    this.ready = start();
    this.ready.catch(() => {}); // no WebGL: reported when a scan is opened
    return () => {
      nv.cleanup(); // listeners and observers
      nv.volumes = [];
      nv.mediaUrlMap.clear();
      canvas.getContext("webgl2")?.getExtension("WEBGL_lose_context")?.loseContext(); // frees the graphics memory now
      canvas.remove();
    };
  }

  private vol(i: number): Vol | null {
    const v = this.nv.volumes?.[i];
    return v ? (v as unknown as Vol) : null;
  }

  private hover(loc: Loc) {
    const v = loc.values || [];
    const hu = v[0] ? Math.round(v[0].value) : null;
    const spotLabel = v[2] ? Math.round(v[2].value) : 0;
    const spot = this.findings && this.shownSpots.includes(spotLabel) ? this.findings.items[spotLabel - 1] : null;
    const organKey = v[1] ? this.labelToKey[Math.round(v[1].value)] : undefined;
    this.onHover({
      hu,
      spot: spot ? `${spot.name} · report ${spot.ids.join(", ")}` : null,
      organ: organKey ? this.organs[organKey]?.display_name || organKey.replace(/_/g, " ") : null,
    });
  }

  // Opening a scan has two steps. download() gets everything and leaves the open scan as it is, so a failed or
  // outdated request changes nothing. show() then swaps the scans at once.
  async download(sessionId: string, hasSeg: boolean, hasFindings: boolean, preset: WindowPreset, signal: AbortSignal): Promise<ScanVolumes> {
    const get = async (path: string, file: string, opts: { colormap?: string; cal_min?: number; cal_max?: number; opacity?: number }) => {
      const r = await fetch(`/api/sessions/${sessionId}/${path}`, { signal });
      if (!r.ok) throw new Error(`${path}: HTTP ${r.status}`);
      return NVImage.loadFromUrl({ url: await r.arrayBuffer(), name: `${sessionId}_${file}.nii.gz`, trustCalMinMax: this.nv.opts.trustCalMinMax, ...opts });
    };
    const [lo, hi] = WINDOWS[preset].range;
    const jobs = [get("ct", "ct", { colormap: "gray", cal_min: lo, cal_max: hi })];
    if (hasSeg) jobs.push(get("seg", "seg", { opacity: this.maskOpacity }));
    if (hasFindings) jobs.push(get("findings_mask", "findings", { opacity: 0.9 }));
    const [volumes] = await Promise.all([Promise.all(jobs), this.ready]);
    return volumes;
  }

  show(volumes: ScanVolumes, organs: Organs, findings: Findings | null) {
    this.clear();
    this.organs = organs;
    for (const [k, o] of Object.entries(organs)) this.labelToKey[Number(o.label_id)] = k;
    this.findings = findings;
    for (const vol of volumes) this.nv.addVolume(vol);
    this.reset();
    this.nameVolumes();
  }

  // Takes the scan out of the viewer and out of memory.
  clear() {
    this.organs = {};
    this.labelToKey = {};
    this.findings = null;
    this.shownSpots = [];
    for (const vol of [...this.nv.volumes].reverse()) this.nv.removeVolume(vol);
    this.nv.mediaUrlMap.clear(); // NiiVue keeps every volume it loaded in this map (about 141 MB per scan)
    this.nameVolumes();
  }

  // the loaded files as data-volumes on the canvas, so a browser test can compare them with the header
  private nameVolumes() {
    if (this.nv.canvas) this.nv.canvas.dataset.volumes = this.nv.volumes.map((x) => x.name).join(" ");
  }

  setWindow(preset: WindowPreset) {
    const ct = this.vol(0);
    if (!ct) return;
    [ct.cal_min, ct.cal_max] = WINDOWS[preset].range;
    this.nv.updateGLVolume();
  }

  setView(mode: ViewMode) {
    this.mode = mode;
    if (mode === "multiplanar") this.nv.setCustomLayout(WIDE_LAYOUT);
    else this.nv.clearCustomLayout();
    this.nv.setSliceType(SLICE[mode]);
  }

  setMaskOpacity(x: number) {
    this.maskOpacity = x;
    if (!this.vol(1)) return;
    this.nv.setOpacity(1, this.shownSpots.length ? x * 0.4 : x);
    this.nv.updateGLVolume();
  }

  // chosen: null = every organ; else the label ids to colour
  private organColours(chosen: number[] | null) {
    const seg = this.vol(1);
    if (!seg || !Object.keys(this.organs).length) return;
    const ids = Object.values(this.organs)
      .map((o) => Number(o.label_id))
      .filter((id) => id > 0)
      .sort((a, b) => a - b);
    const R = [0], G = [0], B = [0], A = [0], I = [0], labels = ["background"];
    const colours = organColourMap(this.labelToKey, this.colourMode);
    for (const id of ids) {
      const [r, g, b] = colours[id] || colorForLabel(id);
      R.push(r); G.push(g); B.push(b); I.push(id);
      A.push(chosen === null || chosen.includes(id) ? 255 : 0);
      labels.push(this.labelToKey[id] || `label_${id}`);
    }
    // A NIfTI label volume (intent 1002) keeps label 0 transparent in NiiVue 0.69's atlas shader.
    seg.hdr.intent_code = 1002;
    seg.setColormapLabel({ R, G, B, A, I, labels });
  }

  private spotColours(show: number[]) {
    this.shownSpots = show;
    const vol = this.vol(2);
    if (!vol || !this.findings) return;
    const all = this.findings.items.filter((it) => it.label).map((it) => it.label as number).sort((a, b) => a - b);
    const R = [0], G = [0], B = [0], A = [0], I = [0], labels = ["background"];
    for (const lab of all) {
      const [r, g, b] = spotColour(lab, show);
      R.push(r); G.push(g); B.push(b); I.push(lab);
      A.push(show.includes(lab) ? 255 : 0);
      labels.push(this.findings.items[lab - 1].name);
    }
    vol.hdr.intent_code = 1002;
    vol.setColormapLabel({ R, G, B, A, I, labels });
    this.nv.setOpacity(2, 0.9);
  }

  private jumpToMM(mm: ArrayLike<number>, zoom = 1.8) {
    // NiiVue 0.69: pan2Dxyzmm is an OFFSET; a 2D tile shows (volumeExtentMM - pan) / zoom.
    // To centre point p: pan = C - zoom * p, with C = the volume centre in mm.
    this.nv.scene.crosshairPos = this.nv.mm2frac([mm[0], mm[1], mm[2]]);
    const c = this.nv.frac2mm([0.5, 0.5, 0.5]);
    this.nv.setPan2Dxyzmm([c[0] - zoom * mm[0], c[1] - zoom * mm[1], c[2] - zoom * mm[2], zoom]);
    this.nv.drawScene();
  }

  private centreOf(labelId: number): ArrayLike<number> | null {
    // fallback when organs.json has no centroid: mean voxel of the label (every 2nd voxel in-plane)
    const seg = this.vol(1);
    if (!seg) return null;
    const [, nx, ny, nz] = seg.dims;
    let sx = 0, sy = 0, sz = 0, n = 0;
    for (let z = 0; z < nz; z++)
      for (let y = 0; y < ny; y += 2)
        for (let x = 0; x < nx; x += 2)
          if (seg.img[z * nx * ny + y * nx + x] === labelId) { sx += x; sy += y; sz += z; n++; }
    return n ? seg.vox2mm([sx / n, sy / n, sz / n], seg.matRAS) : null;
  }

  // Show these organs and the spots VoxTell marked in them. Returns the legend, or null if none is in this scan.
  focus(keys: string[], only: number[] | null = null): Focus | null {
    const f = focusFor(keys, this.organs, this.findings, only);
    if (!f) return null;
    this.organColours(f.keys.map((k) => Number(this.organs[k].label_id)));
    this.spotColours(f.spotLabels);
    const ct = this.vol(0);
    if (f.jumpTo && f.jumpTo.centre_vox && ct) {
      this.jumpToMM(ct.vox2mm(f.jumpTo.centre_vox, ct.matRAS));
      this.nv.setOpacity(1, this.maskOpacity * 0.4); // organ faint, so the spot is not mixed with the organ colour
    } else {
      const o = this.organs[f.keys[0]];
      const mm = o.centroid_mm || this.centreOf(Number(o.label_id));
      if (mm) this.jumpToMM(mm);
      this.nv.setOpacity(1, this.maskOpacity);
    }
    this.nv.updateGLVolume();
    return f;
  }

  // Back to the first view: all organs coloured, no spots, no zoom.
  reset() {
    this.organColours(null);
    this.spotColours([]);
    if (this.vol(1)) this.nv.setOpacity(1, this.maskOpacity);
    this.nv.setPan2Dxyzmm([0, 0, 0, 1]);
    this.nv.updateGLVolume();
  }
}
