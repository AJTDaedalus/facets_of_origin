// Geometry for the wall editor (TASKS T3.8). Everything is in squares.
export type Seg = { id: number; a: number[]; b: number[]; kind: "wall" | "door" | "window";
                    closed: boolean; locked: boolean; secret: boolean };
export type Light = { id: number; x: number; y: number; dim: number; bright: number; color: string };

/** Snap to the nearest half square, the corners and edge midpoints walls usually run between. */
export function snapHalf(v: number, free = false): number {
  return free ? Math.round(v * 100) / 100 : Math.round(v * 2) / 2;
}

export function distToSeg(p: { x: number; y: number }, a: number[], b: number[]): number {
  const dx = b[0] - a[0], dy = b[1] - a[1];
  const len2 = dx * dx + dy * dy;
  const t = len2 === 0 ? 0 : Math.max(0, Math.min(1, ((p.x - a[0]) * dx + (p.y - a[1]) * dy) / len2));
  return Math.hypot(p.x - (a[0] + t * dx), p.y - (a[1] + t * dy));
}

/** The segment nearest to p within `reach` squares, or null. */
export function nearestSeg<T extends { a: number[]; b: number[] }>(segs: T[], p: { x: number; y: number }, reach = 0.25): T | null {
  let best: T | null = null, bd = reach;
  for (const s of segs) {
    const d = distToSeg(p, s.a, s.b);
    if (d <= bd) { best = s; bd = d; }
  }
  return best;
}

export function nearestLight(lights: Light[], p: { x: number; y: number }, reach = 0.4): Light | null {
  let best: Light | null = null, bd = reach;
  for (const l of lights) {
    const d = Math.hypot(l.x - p.x, l.y - p.y);
    if (d <= bd) { best = l; bd = d; }
  }
  return best;
}

export const KIND_COLOR: Record<string, string> = { wall: "#4fc3f7", door: "#ffb74d", window: "#81c784" };
