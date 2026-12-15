// Pure helpers for what the viewer shows: organ names, which spots to show, the legend rows, example questions.
// No browser or NiiVue here, so `npm test` can check them with plain Node.
import type { Findings, FindingItem, Organs } from "../api.ts";

export type RGB = [number, number, number];

// Organ colours, chosen by label id; soft enough that marked spots stand out on top.
export const ORGAN_PALETTE: RGB[] = [
  [226, 122, 112], [111, 176, 214], [176, 142, 214], [124, 196, 150],
  [226, 178, 104], [214, 128, 170], [96, 190, 182], [222, 150, 96],
  [140, 150, 222], [172, 204, 110], [90, 186, 206], [222, 110, 136],
  [214, 196, 96], [112, 160, 226], [96, 196, 160], [200, 120, 214],
];

// Bright colours for marked spots, in the order they are shown (the first spot is always red).
export const SPOT_PALETTE: RGB[] = [[255, 59, 48], [255, 214, 10], [0, 229, 255], [255, 105, 180], [255, 149, 0], [52, 199, 89]];
export const SPOT_NAMES = ["red", "yellow", "cyan", "pink", "orange", "green"];
export const NOT_MARKED = "I could not mark the exact spot";
export const SPOT_DISCLAIMER = "Spots are placed by a computer program and can be wrong.";

export function colorForLabel(labelId: number): RGB {
  if (labelId <= 0) return [0, 0, 0];
  return ORGAN_PALETTE[(labelId - 1) % ORGAN_PALETTE.length];
}

export function organName(organs: Organs, key: string): string {
  return organs[key]?.display_name || key.replace(/_/g, " ");
}

// "Right lung" instead of its three lobes; other organs by name.
export function organGroupName(keys: string[], organs: Organs): string {
  const lobes = (side: string) => keys.filter((k) => k.startsWith("lung_") && k.endsWith(side));
  const names = (ks: string[]) => ks.map((k) => organName(organs, k)).join(", ");
  const r = lobes("right");
  const l = lobes("left");
  const out: string[] = [];
  if (r.length && l.length) out.push(r.length === 3 && l.length === 2 ? "Both lungs" : names([...r, ...l]));
  else if (r.length) out.push(r.length === 3 ? "Right lung" : names(r));
  else if (l.length) out.push(l.length === 2 ? "Left lung" : names(l));
  out.push(...keys.filter((k) => !k.startsWith("lung_")).map((k) => organName(organs, k)));
  return out.join(", ");
}

export type LegendRow = {
  name: string;
  ids: string[];
  sizeMm: number | null;
  colour: RGB | null; // null: could not be marked
  colourName: string | null;
};

export type Focus = {
  keys: string[]; // organs present in this scan
  title: string;
  rows: LegendRow[];
  spotLabels: number[]; // findings.nii.gz labels to show
  jumpTo: FindingItem | null; // the biggest marked spot, or null: go to the organ centre
  wholeOrgan: boolean; // no spot: the whole organ is shown, not the exact place
};

// What to show for a question about these organs: the organs, the spots VoxTell marked in them,
// and the focal findings it could not mark (said plainly, never guessed).
// only: the findings the question is about (indices into findings.items); another finding in the same organ is
// then not shown, so it cannot be mistaken for the answer. null = the organ in general: every finding in it.
export function focusFor(organKeys: string[], organs: Organs, findings: Findings | null, only: number[] | null = null): Focus | null {
  const keys = organKeys.filter((k) => organs[k]);
  if (!keys.length) return null;
  const items = findings ? findings.items.filter((it, i) => (!only || only.includes(i)) && (it.organs || []).some((k) => keys.includes(k))) : [];
  const spots = items.filter((it) => it.label);
  const unmarked = items.filter((it) => it.kind === "focal" && !it.label);
  const rows: LegendRow[] = [
    ...spots.map((it, i) => ({
      name: it.name,
      ids: it.ids,
      sizeMm: it.size_mm ? Math.round(it.size_mm) : null,
      colour: SPOT_PALETTE[i % SPOT_PALETTE.length],
      colourName: SPOT_NAMES[i % SPOT_NAMES.length],
    })),
    ...unmarked.map((it) => ({ name: it.name, ids: it.ids, sizeMm: it.size_mm ? Math.round(it.size_mm) : null, colour: null, colourName: null })),
  ];
  const jumpTo = spots.length ? spots.reduce((a, b) => ((b.ml || 0) > (a.ml || 0) ? b : a)) : null;
  return {
    keys,
    title: organGroupName(keys, organs),
    rows,
    spotLabels: spots.map((it) => it.label as number),
    jumpTo,
    wholeOrgan: spots.length === 0,
  };
}

// Lungs are black in the soft-tissue setting, so lungs get the lung setting. Fluid around the lung is soft tissue.
export function windowFor(f: Focus): "lung" | "soft" {
  const airy = f.keys.every((k) => k.startsWith("lung_") || k === "trachea");
  return airy && !(f.rows.length > 0 && f.rows.every((r) => r.name === "fluid")) ? "lung" : "soft";
}

// Colour of a shown spot label: follows the order in focusFor (red first).
export function spotColour(label: number, shown: number[]): RGB {
  const i = Math.max(0, shown.indexOf(label));
  return SPOT_PALETTE[i % SPOT_PALETTE.length];
}

// Example questions from the organs this report talks about; one click asks them.
export function suggestionsFor(findings: Findings | null, organs: Organs): string[] {
  const qs = ["What is the most important thing in my report?"];
  const seen = new Set<string>();
  for (const it of findings?.items || []) {
    if (it.kind === "text" || !(it.organs || []).length) continue;
    const k = (it.organs as string[])[0];
    const name = k.startsWith("lung_") ? "lungs" : k.startsWith("kidney") ? "kidneys" : organName(organs, k).toLowerCase();
    if (seen.has(name)) continue;
    seen.add(name);
    qs.push(name.endsWith("s") ? `Are my ${name} okay?` : `What does my report say about my ${name}?`);
    if (qs.length >= 4) break;
  }
  if (qs.length === 1) qs.push("Can you explain my report in simple words?");
  return qs;
}

// "Chest" for "chest"; report sections come in lower case.
export const titleCase = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);

// Overview colours ("group" is the default): "each" = one colour per label; "group" = one colour per body group
// (all ribs, the right lung, the spine...); "gradient" = the group's colour, darker to lighter from first to last member.
export type ColourMode = "each" | "group" | "gradient";
const GROUPS: [RegExp, string, RGB][] = [
  [/^lung_.*_right$/, "right lung", [96, 150, 214]],
  [/^lung_.*_left$/, "left lung", [120, 196, 150]],
  [/^rib_|^costal_cartilages$|^sternum$/, "ribs", [226, 208, 150]],
  [/^vertebrae_|^sacrum$/, "spine", [176, 142, 214]],
  [/^(clavicula|scapula|humerus|hip|femur|skull)_?/, "other bones", [232, 222, 200]],
  [/^liver$/, "liver", [178, 100, 84]], // warm brown-red, so it does not blend with the bones
  [/^heart$|^atrial_appendage|^pulmonary_(vein|artery)/, "heart", [214, 112, 150]],
  [/^aorta$|artery|^brachiocephalic_trunk$/, "arteries", [226, 96, 96]],
  [/vein|vena_cava/, "veins", [96, 120, 222]],
  [/^(autochthon|iliopsoas|gluteus)_/, "muscles", [190, 110, 96]],
  [/^kidney_|^adrenal_gland_|^urinary_bladder$/, "kidneys", [96, 190, 182]],
  [/^(esophagus|stomach|duodenum|small_bowel|colon)$/, "bowel", [214, 160, 110]],
];

export function groupOf(key: string): string | null {
  return GROUPS.find(([re]) => re.test(key))?.[1] ?? null;
}

// "rib_left_2" < "rib_left_10"; vertebrae from top (C) to bottom (L, S).
function order(a: string, b: string): number {
  const rank = (k: string) => { const m = k.match(/vertebrae_([CTLS])(\d+)/); return m ? "CTLS".indexOf(m[1]) * 100 + Number(m[2]) : 0; };
  return rank(a) - rank(b) || a.localeCompare(b, "en", { numeric: true });
}

export function organColourMap(keyById: Record<number, string>, mode: ColourMode): Record<number, RGB> {
  const out: Record<number, RGB> = {};
  const members: Record<string, number[]> = {};
  for (const [id, key] of Object.entries(keyById)) {
    const g = mode === "each" ? null : groupOf(key);
    if (g) (members[g] ||= []).push(Number(id));
    else out[Number(id)] = colorForLabel(Number(id));
  }
  for (const [g, ids] of Object.entries(members)) {
    const base = GROUPS.find(([, name]) => name === g)![2];
    ids.sort((a, b) => order(keyById[a], keyById[b]));
    ids.forEach((id, i) => {
      const t = mode === "gradient" && ids.length > 1 ? i / (ids.length - 1) : 0.5;
      const f = 0.65 + 0.6 * t; // 0.65x (darker) .. 1.25x (lighter)
      out[id] = base.map((c) => Math.min(255, Math.round(c * f))) as RGB;
    });
  }
  return out;
}
