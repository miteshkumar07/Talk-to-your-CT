// Run: npm test  (Node runs TypeScript directly; no browser needed)
import { test } from "node:test";
import assert from "node:assert/strict";
import { focusFor, organGroupName, spotColour, suggestionsFor, windowFor, SPOT_PALETTE } from "./focus.ts";
import type { Findings, Organs } from "../api.ts";

const organs: Organs = {
  lung_upper_lobe_right: { label_id: 10, display_name: "Right upper lobe" },
  lung_middle_lobe_right: { label_id: 11, display_name: "Right middle lobe" },
  lung_lower_lobe_right: { label_id: 12, display_name: "Right lower lobe" },
  lung_upper_lobe_left: { label_id: 13, display_name: "Left upper lobe" },
  lung_lower_lobe_left: { label_id: 14, display_name: "Left lower lobe" },
  kidney_right: { label_id: 2, display_name: "Right kidney" },
  kidney_left: { label_id: 3, display_name: "Left kidney" },
  liver: { label_id: 5, display_name: "Liver" },
};

const findings: Findings = {
  cards: [],
  items: [
    { kind: "focal", name: "cyst", organs: ["kidney_right"], ids: ["A10"], size_mm: 10, label: 1, ml: 0.4, centre_vox: [1, 2, 3] },
    { kind: "focal", name: "stone", organs: ["kidney_right", "kidney_left"], ids: ["A11"] },
    { kind: "focal", name: "cyst", organs: ["liver"], ids: ["A2"], size_mm: 26, label: 3, ml: 9 },
    { kind: "organ", name: "emphysema", organs: ["lung_upper_lobe_left"], ids: ["C1"] },
  ],
};

test("lobes are grouped into lungs", () => {
  const right = ["lung_upper_lobe_right", "lung_middle_lobe_right", "lung_lower_lobe_right"];
  assert.equal(organGroupName(right, organs), "Right lung");
  assert.equal(organGroupName([...right, "lung_upper_lobe_left", "lung_lower_lobe_left"], organs), "Both lungs");
  assert.equal(organGroupName(["kidney_right", "kidney_left"], organs), "Right kidney, Left kidney");
});

test("kidneys: cyst marked in red, stone said plainly as not marked", () => {
  const f = focusFor(["kidney_right", "kidney_left"], organs, findings)!;
  assert.deepEqual(f.spotLabels, [1]);
  assert.equal(f.rows.length, 2);
  assert.equal(f.rows[0].colourName, "red");
  assert.equal(f.rows[1].colour, null);
  assert.equal(f.jumpTo?.name, "cyst");
  assert.equal(f.wholeOrgan, false);
});

test("an organ without spots shows the whole organ", () => {
  const f = focusFor(["lung_upper_lobe_left"], organs, findings)!;
  assert.equal(f.wholeOrgan, true);
  assert.deepEqual(f.spotLabels, []);
});

test("organ missing from the scan gives null", () => {
  assert.equal(focusFor(["pancreas"], organs, findings), null);
});

test("spot colours follow the shown order", () => {
  assert.deepEqual(spotColour(3, [3, 1]), SPOT_PALETTE[0]);
  assert.deepEqual(spotColour(1, [3, 1]), SPOT_PALETTE[1]);
});

test("example questions come from the report's organs", () => {
  const qs = suggestionsFor(findings, organs);
  assert.equal(qs[0], "What is the most important thing in my report?");
  assert.ok(qs.includes("Are my kidneys okay?"));
  assert.ok(qs.includes("What does my report say about my liver?"));
  assert.ok(qs.length <= 4);
});

test("only the finding asked about is shown, never another one in the same organ", () => {
  const stone = focusFor(["kidney_right"], organs, findings, [1])!; // the stone has no mark, the cyst has one
  assert.equal(stone.jumpTo, null);
  assert.deepEqual(stone.spotLabels, []);
  assert.deepEqual(stone.rows.map((r) => r.name), ["stone"]);
  assert.equal(stone.wholeOrgan, true);
  assert.equal(focusFor(["kidney_right"], organs, findings, [0])!.jumpTo?.name, "cyst");
  assert.deepEqual(focusFor(["kidney_right"], organs, findings, [])!.rows, []);
});

test("lungs open in the lung setting, other organs and lung fluid in soft tissue", () => {
  assert.equal(windowFor(focusFor(["lung_upper_lobe_left"], organs, findings)!), "lung");
  assert.equal(windowFor(focusFor(["liver"], organs, findings)!), "soft");
  const fluid: Findings = { cards: [], items: [{ kind: "focal", name: "fluid", organs: ["lung_lower_lobe_left"], ids: ["C1"], label: 1 }] };
  assert.equal(windowFor(focusFor(["lung_lower_lobe_left"], organs, fluid)!), "soft");
});

test("group colours: all ribs one colour, the right lung one colour, the liver not like the bones", async () => {
  const { organColourMap, groupOf } = await import("./focus.ts");
  const keys: Record<number, string> = { 1: "rib_left_1", 2: "rib_right_12", 3: "lung_upper_lobe_right", 4: "lung_lower_lobe_right", 5: "liver", 6: "hip_left", 7: "spleen" };
  const c = organColourMap(keys, "group");
  assert.deepEqual(c[1], c[2]);
  assert.deepEqual(c[3], c[4]);
  assert.notDeepEqual(c[5], c[6]);
  assert.equal(groupOf("spleen"), null);
  const g = organColourMap(keys, "gradient");
  assert.notDeepEqual(g[1], g[2]);
});
