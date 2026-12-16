// Small formatting helpers for 5e numbers.
export const mod = (score: number): number => Math.floor((score - 10) / 2);
export const signed = (n: number): string => (n >= 0 ? `+${n}` : `${n}`);
export const list = (xs: unknown): any[] => (Array.isArray(xs) ? xs : []);
export const text = (v: unknown): string[] =>
  Array.isArray(v) ? v.map(String) : typeof v === "string" && v ? [v] : [];
export const crLabel = (cr: number): string =>
  cr === 0.125 ? "1/8" : cr === 0.25 ? "1/4" : cr === 0.5 ? "1/2" : String(cr);
export type Roller = (expr: string, label: string) => void;
