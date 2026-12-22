// A rolled table result on its way to the encounter builder (T7.9): the campaign page shows the Encounters tab,
// and the builder takes this once and clears it.
export type Fight = { name: string; monsters: { slug: string; count: number; name: string }[];
                      unmatched: string[]; rolled: { dice: string; total: number }[]; text: string };
export const fight = $state<{ next: Fight | null }>({ next: null });
