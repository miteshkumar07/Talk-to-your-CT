import assert from "node:assert/strict";
import { test } from "node:test";
import { reportRegions, sourceLabel, sourceRegions } from "./report.ts";

const report = {
  sentences: [
    { id: "C1", section: "chest", text: "The lungs are clear." },
    { id: "A1", section: "abdomen", text: "A cyst in the right kidney." },
    { id: "A2", section: "abdomen", text: "The liver is normal." },
    { id: "P1", section: "pelvis", text: "The bladder is normal." },
  ],
  impression: [
    { id: "I1", region: "abdomen", text: "Small cyst in the right kidney." },
    { id: "I2", region: "chest", text: "No lung findings." },
  ],
};

test("regions in report order, impression under its own region", () => {
  const r = reportRegions(report);
  assert.deepEqual(r.map((x) => x.title), ["Chest", "Abdomen", "Pelvis"]);
  assert.deepEqual(r[1].findings.map((s) => s.id), ["A1", "A2"]);
  assert.deepEqual(r[1].impression.map((s) => s.id), ["I1"]);
  assert.deepEqual(r[0].impression.map((s) => s.id), ["I2"]);
  assert.equal(r[2].impression.length, 0);
});

test("a text report with one impression block keeps it as its own last region", () => {
  const r = reportRegions({ sentences: [{ id: "S1", section: "report", text: "x" }], impression: [{ id: "I1", region: "impression", text: "y" }] });
  assert.deepEqual(r.map((x) => x.title), ["Report", "Impression"]);
});

test("cited ids are shown as region names, never as ids", () => {
  assert.equal(sourceLabel("A2", report), "Abdomen");
  assert.equal(sourceLabel("I1", report), "Abdomen impression");
  assert.equal(sourceLabel("I1", { impression: [{ id: "I1", region: "impression", text: "y" }] }), "Impression");
  assert.equal(sourceLabel("Z9", report), "Report");
  assert.deepEqual(sourceRegions(["A1", "I1", "C1", "A2"], report), ["Abdomen", "Chest"]);
});
