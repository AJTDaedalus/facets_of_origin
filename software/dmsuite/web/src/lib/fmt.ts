// Small formatting helpers for 5e numbers.
export const mod = (score: number): number => Math.floor((score - 10) / 2);
export const signed = (n: number): string => (n >= 0 ? `+${n}` : `${n}`);
export const list = (xs: unknown): any[] => (Array.isArray(xs) ? xs : []);
export const text = (v: unknown): string[] =>
  Array.isArray(v) ? v.map(String) : typeof v === "string" && v ? [v] : [];
export const crLabel = (cr: number): string =>
  cr === 0.125 ? "1/8" : cr === 0.25 ? "1/4" : cr === 0.5 ? "1/2" : String(cr);
export type CardKind = "attack" | "damage" | "save" | "check" | "initiative" | "spell";
/** Send a roll to the table; `kind` makes it a card in the log (TASKS T2.11). */
/** Extra card fields: a damage card's type and whether it's magical (T3.11). */
export type CardExtra = { type?: string; magical?: boolean };
export type Roller = (expr: string, label: string, kind?: CardKind, target?: string | number, extra?: CardExtra) => void;
export const DAMAGE_TYPES = ["acid", "bludgeoning", "cold", "fire", "force", "lightning", "necrotic", "piercing",
                             "poison", "psychic", "radiant", "slashing", "thunder"];
