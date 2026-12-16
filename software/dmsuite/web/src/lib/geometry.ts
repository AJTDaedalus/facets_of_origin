// Map maths shared by the table views. Positions are in squares; a square is 5 ft.
export type Rule = "five" | "alternating";

/** Squares moved between two squares under the 5e diagonal rule (DECISIONS / TASKS T2.7). */
export function squareDistance(dx: number, dy: number, rule: Rule): number {
  const a = Math.abs(Math.round(dx)), b = Math.abs(Math.round(dy));
  const long = Math.max(a, b), short = Math.min(a, b);
  return rule === "alternating" ? long + Math.floor(short / 2) : long;
}

/** Feet between the squares holding two points. */
export function feetBetween(x1: number, y1: number, x2: number, y2: number, rule: Rule): number {
  return 5 * squareDistance(Math.floor(x2) - Math.floor(x1), Math.floor(y2) - Math.floor(y1), rule);
}

/** The free square nearest (cx, cy), searching outwards ring by ring; `taken` holds "x,y" keys. */
export function freeSquare(cx: number, cy: number, taken: Set<string>, cols: number, rows: number) {
  const fx = Math.floor(cols), fy = Math.floor(rows);
  for (let ring = 0; ring < Math.max(fx, fy); ring++) {
    for (let dy = -ring; dy <= ring; dy++) for (let dx = -ring; dx <= ring; dx++) {
      if (Math.max(Math.abs(dx), Math.abs(dy)) !== ring) continue;
      const x = cx + dx, y = cy + dy;
      if (x >= 0 && y >= 0 && x < fx && y < fy && !taken.has(`${x},${y}`)) return { x, y };
    }
  }
  return { x: Math.max(0, Math.min(fx - 1, cx)), y: Math.max(0, Math.min(fy - 1, cy)) };
}

/** A short label for a token: its initial, plus its number if the name ends in one ("Goblin 2" -> "G2"). */
export function tokenLabel(name: string): string {
  const n = name.match(/(\d+)\s*$/);
  return (name.trim()[0] ?? "?").toUpperCase() + (n ? n[1] : (name.trim()[1] ?? ""));
}

/** Where a token of `size` squares lands when dropped with its centre at (cx, cy). */
export function snap(cx: number, cy: number, size: number, free: boolean, cols: number, rows: number) {
  let x = cx - size / 2, y = cy - size / 2;
  if (!free) {
    const step = size < 1 ? 0.5 : 1;
    x = Math.round(x / step) * step; y = Math.round(y / step) * step;
  }
  const clamp = (v: number, n: number) => Math.min(Math.max(0, n - size), Math.max(0, v));
  return { x: clamp(x, cols), y: clamp(y, rows) };
}
