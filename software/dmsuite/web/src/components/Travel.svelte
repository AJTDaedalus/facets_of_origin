<script lang="ts">
  // One leg of a day's travel (T7.10): the server works it out, and "Travel" moves the clock.
  import { api } from "../lib/api";

  let { campaign, today = null, openFight }:
    { campaign: number; today?: any;
      openFight: (name: string, text: string) => void } = $props();
  // its own list: the Tables pane's follows that pane's search
  let tables = $state<{ id: string; name: string; ok: boolean }[]>([]);
  $effect(() => { api("GET", `/api/campaigns/${campaign}/rolltables`).then((r: any) => (tables = r)).catch(() => {}); });
  let pace = $state("normal");
  let n = $state<number | null>(8);
  let unit = $state<"hours" | "miles">("hours");
  let difficult = $state(false);
  let table = $state("");
  let every = $state(4);
  let sofar = $state(0);
  let plan = $state<any>(null);
  let done = $state<any>(null);
  let error = $state("");
  let busy = $state(false);

  const body = (dry: boolean) => ({ pace, [unit]: Number(n), difficult, dry, ...(table ? { table, every: Number(every) } : {}) });
  $effect(() => {
    today;                                              // a rest, or the clock moved by hand
    api("GET", `/api/campaigns/${campaign}/travel`).then((r: any) => (sofar = r.today_hours)).catch(() => {});
  });
  // the plan follows the form; a late answer to an older question is dropped
  let asked = 0;
  $effect(() => {
    pace; unit; difficult; sofar;
    const ok = n !== null && Number(n) > 0;
    const mine = ++asked;
    if (!ok) { plan = null; return; }
    const h = setTimeout(async () => {
      try { const r = await api("POST", `/api/campaigns/${campaign}/travel`, { ...body(true), table: undefined, every: undefined });
            if (mine === asked) { plan = r; error = ""; } }
      catch (err) { if (mine === asked) { plan = null; error = (err as Error).message; } }
    }, 200);
    return () => clearTimeout(h);
  });
  async function go() {
    error = ""; busy = true;
    try {
      done = await api("POST", `/api/campaigns/${campaign}/travel`, body(false));
      sofar = done.today_hours;
    } catch (err) { error = (err as Error).message; }
    finally { busy = false; }
  }
</script>

<section class="stack travel" aria-labelledby="travel-h" data-testid="travel">
  <h4 id="travel-h">Travel</h4>
  <div class="row">
    <input class="num" type="number" min="0" max="200" step="any" bind:value={n} aria-label="How far or how long" data-testid="travel-n" />
    <select bind:value={unit} aria-label="Hours or miles" data-testid="travel-unit"><option value="hours">hours</option><option value="miles">miles</option></select>
    <select bind:value={pace} aria-label="Pace" data-testid="travel-pace">
      <option value="fast">fast</option><option value="normal">normal</option><option value="slow">slow</option></select>
  </div>
  <label class="row small-text"><input type="checkbox" bind:checked={difficult} data-testid="travel-rough" /> difficult terrain</label>
  <div class="row small-text">
    <select class="grow" bind:value={table} aria-label="Encounter table to roll on the way" data-testid="travel-table">
      <option value="">no encounter rolls</option>{#each tables.filter((t) => t.ok) as t (t.id)}<option value={t.id}>{t.name}</option>{/each}</select>
    {#if table}<label class="row">every <input class="num" type="number" min="0.25" max="24" step="any" bind:value={every} data-testid="travel-every" /> h</label>{/if}
  </div>
  {#if plan}
    <p class="small-text" data-testid="travel-plan">{plan.miles} miles in {plan.hours} hours. {plan.effect}.
      {#if sofar}<span class="muted">{sofar} hours travelled so far today.</span>{/if}</p>
    {#if plan.saves.length}<p class="small-text warn" data-testid="travel-march">Forced march past 8 hours: a CON save for each hour,
      {plan.saves.map((d: number) => `DC ${d}`).join(", ")}.</p>{/if}
  {/if}
  <button class="small" disabled={!plan || busy} onclick={go} data-testid="travel-go">Travel</button>
  {#if error}<p class="error small-text">{error}</p>{/if}
  {#if done?.rolls?.length}
    <div class="stack small-text" data-testid="travel-rolls">
      {#each done.rolls as r}
        <div class="row"><b class="tabular">{r.at}</b><span class="grow">{r.text}</span>
          <button class="small ghost" onclick={() => openFight(r.table, r.text)} data-testid="travel-fight">Open as a fight</button></div>
      {/each}
    </div>
  {/if}
</section>

<style>
  .travel { gap: var(--s2); border-top: 1px solid var(--hairline); padding-top: var(--s2); }
  h4, p { margin: 0; }
  .num { width: 4.6rem; }
  .warn { color: var(--brass); }
</style>
