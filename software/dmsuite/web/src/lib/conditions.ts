// A short mark per condition for the map (T6.39): two letters each, none shared, so a token's badges can be
// told apart without colour. The tooltip and the token panel give the full names.
export const CONDITION_MARK: Record<string, string> = {
  blinded: "Bl", charmed: "Ch", deafened: "De", frightened: "Fr", grappled: "Gr", incapacitated: "In",
  invisible: "Iv", paralyzed: "Pa", petrified: "Pe", poisoned: "Po", prone: "Pr", restrained: "Re",
  stunned: "St", unconscious: "Un",
};
export const markOf = (c: string) => CONDITION_MARK[c] ?? c.slice(0, 2).replace(/^./, (x) => x.toUpperCase());
