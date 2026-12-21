// Small formatting helpers for 5e numbers.
export const mod = (score: number): number => Math.floor((score - 10) / 2);
export const signed = (n: number): string => (n >= 0 ? `+${n}` : `${n}`);
export const list = (xs: unknown): any[] => (Array.isArray(xs) ? xs : []);
export const text = (v: unknown): string[] =>
  Array.isArray(v) ? v.map(String) : typeof v === "string" && v ? [v] : [];
export const crLabel = (cr: number): string =>
  cr === 0.125 ? "1/8" : cr === 0.25 ? "1/4" : cr === 0.5 ? "1/2" : String(cr);
export type Cover = "half" | "three-quarters";
/** Cover a GM or player can set on an attack (T6.29), and what it adds to AC and Dex saves. */
export const COVERS: [Cover | "", string][] = [["", "no cover"], ["half", "half cover (+2)"], ["three-quarters", "¾ cover (+5)"]];
/** An attack's target may also be behind total cover: no verdict, and the card says it can't be targeted (review N11). */
export type AttackCover = Cover | "total";
export const ATTACK_COVERS: [AttackCover | "", string][] = [...COVERS, ["total", "total cover (can't be targeted)"]];
export type CardKind = "attack" | "damage" | "save" | "check" | "initiative" | "spell";
/** Send a roll to the table; `kind` makes it a card in the log (TASKS T2.11). */
/** Extra card fields: a damage card's type and whether it's magical (T3.11). */
export type CardExtra = { type?: string; magical?: boolean; crit?: boolean; damage?: AttackDamage[];
                          /** the monster token a GM rolls for (T6.26): players' copies drop its numbers */
                          by?: number;
                          /** the stat block's action a monster's attack comes from: the server spends it (T6.46) */
                          action?: string;
                          /** the attacking token, for "within 5 ft" against a prone or paralyzed target (T6.29) */
                          from?: number;
                          /** the target's cover, added to its AC (T6.29) */
                          cover?: AttackCover;
                          /** the roller's own conditions' mode (T6.20); not part of the card */
                          mode?: "adv" | "dis" };
/** Cast a spell from a sheet (T6.17); resolves to "" or the server's reason. */
export type Caster = (msg: Record<string, unknown>, d20: boolean, cond?: "adv" | "dis") => Promise<string>;
/** The damage an attack carries, rolled from the log's Damage button (P6-D4). */
export type AttackDamage = { expr: string; type?: string; magical?: boolean };
/** Whether a roll mode (advantage or disadvantage) applies: one plain d20, and not a damage roll (P6-D3). */
export const takesMode = (raw: string, kind?: CardKind, expr = raw.replace(/\s+/g, "")): boolean =>
  kind !== "damage" && (expr.match(/(?<![\w])1?d20(?!\d)/gi) ?? []).length === 1
  && !/\d+d20/i.test(expr.replace(/(?<![\w])1d20/gi, "d20")) && !/d20(k|r|!|d[hl])/i.test(expr);
export type Roller = (expr: string, label: string, kind?: CardKind, target?: string | number, extra?: CardExtra) => void | Promise<unknown>;
/** A monster token's stat block at the table (T6.26-T6.28): what the server read from its data, the token's
 * state, and what the block's buttons do. */
export type LiveBlock = {
  by: number; who: string; features: Record<string, any>; state: Record<string, any>;
  target: () => number | undefined;
  /** the cover the panel set for its attacks (T6.29) */
  cover?: () => AttackCover | undefined;
  /** spend or give back an action, a use or a spell slot; `slot` is the level a spell is cast with (T6.63).
   *  False when the server refused */
  act: (op: "use" | "undo", key: string, slot?: number) => Promise<boolean>;
  askSave: (p: Record<string, any>) => void;
  /** why legendary actions can't be used now (its own turn, or incapacitated), if they can't (review M8) */
  noLegendary?: string;
};
export const DAMAGE_TYPES = ["acid", "bludgeoning", "cold", "fire", "force", "lightning", "necrotic", "piercing",
                             "poison", "psychic", "radiant", "slashing", "thunder"];

/** "1st", "2nd", "3rd", "4th"... for spell and slot levels */
export const ordinal = (n: number) => `${n}${n === 1 ? "st" : n === 2 ? "nd" : n === 3 ? "rd" : "th"}`;
