// Area templates (TASKS T3.12): the preview shape while one is being placed. The server works out the
// stored outline and which tokens are caught (dmsuite/table/templates.py); this mirrors its shapes.
export type Shape = "sphere" | "cone" | "cube" | "line";
export type Draft = { shape: Shape; origin: number[]; size: number; angle: number; width: number };

/** Corners in squares; `size` and `width` in feet, `angle` in degrees clockwise from east. */
export function outline(t: Draft): number[][] {
  const [ox, oy] = t.origin, n = t.size / 5, a = (t.angle * Math.PI) / 180;
  const dx = Math.cos(a), dy = Math.sin(a), px = -dy, py = dx;
  if (t.shape === "sphere")
    return Array.from({ length: 64 }, (_, i) => [ox + n * Math.cos((i * Math.PI) / 32), oy + n * Math.sin((i * Math.PI) / 32)]);
  if (t.shape === "cone") {
    const ex = ox + dx * n, ey = oy + dy * n;
    return [[ox, oy], [ex + (px * n) / 2, ey + (py * n) / 2], [ex - (px * n) / 2, ey - (py * n) / 2]];
  }
  const h = t.shape === "cube" ? n / 2 : t.width / 10;
  return [[ox + px * h, oy + py * h], [ox + dx * n + px * h, oy + dy * n + py * h],
          [ox + dx * n - px * h, oy + dy * n - py * h], [ox - px * h, oy - py * h]];
}

/** The direction from the origin to a point, snapped to 15 degrees (free with Alt). */
export function aim(origin: number[], at: { x: number; y: number }, free = false): number {
  const deg = ((Math.atan2(at.y - origin[1], at.x - origin[0]) * 180) / Math.PI + 360) % 360;
  return free ? Math.round(deg) : (Math.round(deg / 15) * 15) % 360;
}
