<script lang="ts">
  // Stabilising a dying character (T6.30): a Medicine check at DC 10 with another character, or the GM's call for
  // spare the dying or a healer's kit. Shown on the dying character's token and on their sheet.
  import { api } from "../lib/api";

  let { campaign, char, isGm, me, changed, tries = 0 }:
    { campaign: number; char: number; isGm: boolean; me: number; changed: () => void;
      /** failed Medicine checks so far at 0 HP: each is an action, and the GM keeps an eye on the count (review N6) */
      tries?: number } = $props();
  let chars = $state<{ id: number; name: string; owner: number }[]>([]);
  let healer = $state("");
  let error = $state("");
  let result = $state("");
  $effect(() => {
    let live = true;
    api("GET", `/api/campaigns/${campaign}/characters`).then((r: any) => { if (live) chars = r; }).catch(() => {});
    return () => { live = false; };
  });
  // a GM may roll for anyone; a player rolls with a character of their own, never the dying one
  const healers = $derived(chars.filter((c) => c.id !== char && (isGm || c.owner === me)));
  $effect(() => { if (!healers.some((c) => String(c.id) === healer)) healer = healers.length ? String(healers[0].id) : ""; });
  async function go(how: "medicine" | "spell" | "kit") {
    error = ""; result = "";
    try {
      const r: any = await api("POST", `/api/campaigns/${campaign}/characters/${char}/stabilise`,
                               { how, ...(how === "medicine" ? { healer: Number(healer) } : {}) });
      result = how === "medicine" ? `Medicine ${r.total}: ${r.stable ? "stable" : "not stable"}` : "stable";
      changed();
    } catch (e) { error = (e as Error).message; }
  }
</script>

{#if healers.length || isGm}
<div class="stack stab small-text" data-testid="stabilise">
  <div class="row wrap"><b>Stabilise</b>
    {#if healers.length}
      <select bind:value={healer} aria-label="Who makes the Medicine check" data-testid="stab-healer">
        {#each healers as c (c.id)}<option value={String(c.id)}>{c.name}</option>{/each}</select>
      <button class="small" onclick={() => go("medicine")} disabled={!healer} data-testid="stab-medicine">Medicine, DC 10</button>
    {/if}
    {#if isGm}
      <button class="small ghost" onclick={() => go("spell")} title="Spare the dying, or a like spell: no roll" data-testid="stab-spell">Spare the dying</button>
      <button class="small ghost" onclick={() => go("kit")} title="A healer's kit: no roll" data-testid="stab-kit">Healer's kit</button>
    {/if}
  </div>
  {#if isGm && tries}<span class="muted" data-testid="stab-tries">{tries} failed {tries === 1 ? "try" : "tries"} so far</span>{/if}
  {#if result}<span class="muted" data-testid="stab-result">{result}</span>{/if}
  {#if error}<p class="error">{error}</p>{/if}
</div>
{/if}

<style>
  .stab { gap: var(--s1); }
  .wrap { flex-wrap: wrap; gap: var(--s2); align-items: center; }
</style>
