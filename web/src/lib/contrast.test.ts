import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { contrast, over, parseColour } from "./contrast.ts";

const css = readFileSync(new URL("../styles.css", import.meta.url), "utf8");
// the colour variables of one theme block in styles.css
function theme(selector: string): Record<string, string> {
  const start = css.indexOf(`${selector} {`);
  const block = css.slice(start, css.indexOf("}", start));
  return Object.fromEntries([...block.matchAll(/--([\w-]+):\s*(#[0-9a-f]{6}|rgba\([^)]+\))/gi)].map((m) => [m[1], m[2]]));
}

test("known contrast values", () => {
  assert.equal(contrast(parseColour("#000000"), parseColour("#ffffff")), 21);
  assert.ok(Math.abs(contrast(parseColour("#767676"), parseColour("#ffffff")) - 4.54) < 0.01);
});

for (const [name, selector] of [["dark", ":root"], ["light", ':root[data-theme="light"]']]) {
  test(`small text is readable in the ${name} theme (4.5:1)`, () => {
    const t = theme(selector);
    const solid = (k: string) => parseColour(t[k]);
    const bad: string[] = [];
    const check = (fg: string, where: string, bg = solid(where)) => {
      const c = contrast(solid(fg), bg);
      if (c < 4.5) bad.push(`${fg} on ${where}: ${c.toFixed(2)}`);
    };
    for (const bg of ["bg", "panel", "panel-2", "raise"]) for (const fg of ["text", "text-2", "muted", "faint", "accent", "warn", "bad"]) check(fg, bg);
    for (const fg of ["accent", "warn", "bad"]) check(fg, "accent-soft on panel", over(solid("accent-soft"), solid("panel")));
    check("warn", "warn-soft on panel", over(solid("warn-soft"), solid("panel")));
    check("accent-ink", "accent");
    // legend and readout lie on the CT: the worst case is white bone (dark theme) or black air (light theme)
    const glass = css.match(name === "dark" ? /\n\.legend\.glass[^{]*\{ background: ([^;]+);/ : /\n\[data-theme="light"\] \.legend\.glass[^{]*\{ background: ([^;]+);/)![1];
    const under = parseColour(name === "dark" ? "#ffffff" : "#000000");
    for (const fg of ["text", "muted", "warn", "accent"]) check(fg, "glass over the CT", over(parseColour(glass), under));
    assert.deepEqual(bad, []);
  });
}
