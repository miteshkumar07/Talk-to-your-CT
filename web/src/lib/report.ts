// How the report is shown: as written, one block per body region (chest, abdomen, pelvis), with the
// region's impression under its findings. Sentence ids (C1, A7, I2) stay internal: MedGemma cites them and
// the app checks them, but people see region names and quoted sentences instead.

import type { ImpressionLine, Report, Sentence } from "../api.ts";

export type Region = { key: string; title: string; findings: Sentence[]; impression: ImpressionLine[] };

const ORDER = ["chest", "abdomen", "pelvis"];

export const regionTitle = (key: string) => (key ? key[0].toUpperCase() + key.slice(1).toLowerCase() : "Report");

/** Findings and impression grouped by region, in report order (chest, abdomen, pelvis, then any other). */
export function reportRegions(report: Pick<Report, "sentences" | "impression">): Region[] {
  const by = new Map<string, Region>();
  const get = (key: string) => {
    const k = key.toLowerCase();
    if (!by.has(k)) by.set(k, { key: k, title: regionTitle(k), findings: [], impression: [] });
    return by.get(k)!;
  };
  for (const s of report.sentences ?? []) get(s.section).findings.push(s);
  for (const s of report.impression ?? []) get(s.region).impression.push(s);
  const rank = (k: string) => (ORDER.includes(k) ? ORDER.indexOf(k) : ORDER.length);
  return [...by.values()].sort((a, b) => rank(a.key) - rank(b.key)); // stable: other regions keep their order
}

/** Where a cited sentence comes from, in words: "Abdomen" or "Abdomen impression". */
export function sourceLabel(id: string, report: Pick<Report, "sentences" | "impression"> | null | undefined): string {
  const f = report?.sentences?.find((s) => s.id === id);
  if (f) return regionTitle(f.section);
  const i = report?.impression?.find((s) => s.id === id);
  if (i) return i.region.toLowerCase() === "impression" ? "Impression" : `${regionTitle(i.region)} impression`;
  return "Report";
}

/** The distinct regions a list of cited ids comes from, e.g. ["Chest", "Abdomen"] (for a short source line). */
export function sourceRegions(ids: string[], report: Pick<Report, "sentences" | "impression"> | null | undefined): string[] {
  return [...new Set(ids.map((id) => sourceLabel(id, report).replace(/ impression$/, "")))];
}
