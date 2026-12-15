// WCAG contrast of text on a background, for checking the colours in styles.css (contrast.test.ts).

export type RGBA = [number, number, number, number];

export function parseColour(s: string): RGBA {
  const hex = s.trim().match(/^#([0-9a-f]{6})$/i);
  if (hex) return [0, 2, 4].map((i) => parseInt(hex[1].slice(i, i + 2), 16)).concat(1) as RGBA;
  const n = s.match(/^\s*rgba?\(([^)]+)\)/i)?.[1].split(",").map(Number);
  if (!n || n.length < 3 || n.some(Number.isNaN)) throw new Error(`not a colour: ${s}`);
  return [n[0], n[1], n[2], n[3] ?? 1];
}

/** A see-through colour laid over a solid one. */
export function over(top: RGBA, under: RGBA): RGBA {
  const mix = (i: number) => top[i] * top[3] + under[i] * (1 - top[3]);
  return [mix(0), mix(1), mix(2), 1];
}

function luminance(c: RGBA): number {
  const [r, g, b] = c.slice(0, 3).map((x) => (x / 255 <= 0.04045 ? x / 255 / 12.92 : ((x / 255 + 0.055) / 1.055) ** 2.4));
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

/** 1 (same) to 21 (black on white). Small text needs at least 4.5. */
export function contrast(a: RGBA, b: RGBA): number {
  const [x, y] = [luminance(a), luminance(b)].sort((p, q) => q - p);
  return (x + 0.05) / (y + 0.05);
}
