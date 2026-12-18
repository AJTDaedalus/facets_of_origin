<script lang="ts">
  // During a short rest the GM has called (T4.8), each player spends their PC's hit dice one at a time.
  import { api } from "../lib/api";

  let { campaign, changes = 0 }: { campaign: number; changes?: number } = $props();
  let rest = $state<any>(null);
  let last = $state<any>(null);
  let error = $state("");

  let seq = 0;
  async function load() {
    const mine = ++seq;
    try { const r = await api("GET", `/api/campaigns/${campaign}/rest`); if (mine === seq) rest = r; }
    catch { if (mine === seq) rest = null; }
  }
  $effect(() => { changes; campaign; load(); });
  $effect(() => { campaign; last = null; });

  let busy = $state(false);
  async function spend(char: number, die: string) {
    if (busy) return;
    busy = true;
    error = "";
    try { last = { char, ...(await api("POST", `/api/campaigns/${campaign}/rest/hit-die`, { char, die })) }; await load(); }
    catch (err) { error = (err as Error).message; }
    finally { busy = false; }
  }
  const mine = $derived((rest?.chars ?? []).filter((c: any) => c.mine && !c.broken));
</script>

{#if rest?.open && mine.length}
  <div class="panel stack" data-testid="rest-prompt">
    <h3>Short rest</h3>
    {#each mine as c (c.id)}
      <div class="stack">
        <div class="row"><strong>{c.name}</strong><span class="muted" data-testid="rest-hp">{c.hp}/{c.max_hp} HP</span></div>
        <div class="row">
          {#each Object.entries(c.hit_dice_left) as [die, n]}
            <button class="small" disabled={busy || !n || c.hp >= c.max_hp} onclick={() => spend(c.id, die)} data-testid="rest-spend">
              Spend a {die} ({n} left)</button>
          {/each}
        </div>
        {#if last && last.char === c.id}
          <span class="muted" data-testid="rest-last">rolled {last.roll} {last.con >= 0 ? "+" : "−"} {Math.abs(last.con)} CON: +{last.healed} HP</span>
        {/if}
      </div>
    {/each}
    {#if error}<p class="error">{error}</p>{/if}
  </div>
{/if}

<style>
  .small { font-size: 0.8rem; padding: 0.15rem 0.5rem; }
</style>
