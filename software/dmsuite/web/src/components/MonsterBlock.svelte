<script lang="ts">
  // A monster token's stat block at the table (T6.26-T6.28), over the map beside the token panel: the GM rolls
  // its attacks at the panel's target, asks its saves, and marks recharge, uses and legendary actions.
  import { api } from "../lib/api";
  import type { AttackCover, LiveBlock, Roller } from "../lib/fmt";
  import StatBlock from "./StatBlock.svelte";

  let { campaign, token, roll, target, cover, askSave, changed, close, ownTurn = false }:
    { campaign: number; token: any; roll: Roller; target: () => number | undefined; cover?: () => AttackCover | undefined;
      askSave: (p: Record<string, any>) => void; changed: () => void; close: () => void; ownTurn?: boolean } = $props();
  const INCAPACITATING = ["incapacitated", "paralyzed", "petrified", "stunned", "unconscious"];
  // SRD 5.1, Legendary Actions: at the end of another creature's turn, and not while incapacitated (review M8)
  const noLegendary = $derived((token.conditions ?? []).some((c: string) => INCAPACITATING.includes(c))
    ? `${token.name} is incapacitated and can't take legendary actions`
    : ownTurn ? `It's ${token.name}'s own turn: legendary actions are taken at the end of another creature's turn` : undefined);
  let block = $state<{ slug: string; data: Record<string, any>; features: Record<string, any> } | null>(null);
  let error = $state("");
  const tokId = $derived(token.id);
  // another token clears the old block and error at once, so one monster's actions never sit beside another's
  // state while the fetch is out (review M11)
  let shownFor = -1;
  $effect(() => {
    const id = tokId, slug = token.monster;
    if (id !== shownFor) { shownFor = id; block = null; error = ""; }
    if (block?.slug === slug) return;
    let live = true;
    api("GET", `/api/campaigns/${campaign}/tokens/${id}/monster`)
      .then((r: any) => { if (live) block = { slug, data: r.data, features: r.features }; })
      .catch((e) => { if (live) error = (e as Error).message; });
    return () => { live = false; };
  });
  async function act(op: "use" | "undo", action: string, slot?: number): Promise<boolean> {
    error = "";
    try { await api("POST", `/api/campaigns/${campaign}/tokens/${token.id}/monster`, { op, action, ...(slot ? { slot } : {}) }); changed(); return true; }
    catch (e) { error = (e as Error).message; return false; }
  }
  const live = $derived<LiveBlock | undefined>(block ? {
    by: token.id, who: token.name, features: block.features, state: token.monster_state ?? {},
    target, cover, act, askSave, noLegendary,
  } : undefined);
</script>

<section class="sbfloat" aria-label={`${token.name}'s stat block`} data-testid="tp-block">
  <div class="row sbhead"><b class="grow serif">{token.name}</b>
    <span class="muted small-text">HP {token.hp ?? "?"} / {token.hp_max ?? "?"}{(token.conditions ?? []).length ? ` · ${token.conditions.join(", ")}` : ""}</span>
    <button class="small ghost" onclick={close} aria-label="Close the stat block" data-testid="tp-block-close">Close</button></div>
  {#if error}<p class="error">{error}</p>{/if}
  {#if block && live}<StatBlock d={block.data} {roll} {campaign} {live} />
  {:else if !error}<p class="muted small-text">Loading the stat block…</p>{/if}
</section>

<style>
  /* over the map's right side on a wide screen, so the band under the map (the token panel and the saves)
     stays clear; in the flow on a phone */
  .sbfloat { position: absolute; z-index: 5; top: var(--s2); right: var(--s2); bottom: var(--s2); width: min(28rem, 60%);
             overflow-y: auto; background: var(--surface); border: 1px solid var(--hairline); border-radius: var(--r-panel);
             box-shadow: var(--shadow-float); padding: 0 var(--s2) var(--s2); }
  .sbhead { position: sticky; top: 0; z-index: 1; background: var(--surface); padding: var(--s2) 0; gap: var(--s2); }
  @media (max-width: 760px) { .sbfloat { position: static; width: auto; box-shadow: none; margin-top: var(--s2); } }
</style>
