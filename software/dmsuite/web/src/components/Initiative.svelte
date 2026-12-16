<script lang="ts">
  // The initiative tracker beside the map (TASKS T2.10).
  import { api } from "../lib/api";

  let { campaign, state: tr, isGm, mine, tokens, changed }:
    { campaign: number; state: any; isGm: boolean; mine: (tokenId: number | null) => boolean;
      tokens: any[]; changed: () => void } = $props();
  let error = $state("");
  let extra = $state("");
  const post = async (path: string, body: object = {}) => {
    error = "";
    try { await api("POST", `/api/campaigns/${campaign}/initiative/${path}`, body); changed(); }
    catch (e) { error = (e as Error).message; }
  };
  const current = $derived(tr?.entries?.find((e: any) => e.id === tr.current) ?? null);
  const myTurn = $derived(!!current && mine(current.token));
  const notIn = $derived(tokens.filter((t) => !(tr?.entries ?? []).some((e: any) => e.token === t.id)));
</script>

<div class="panel stack init" data-testid="initiative">
  <div class="row"><h4>Initiative</h4>
    {#if tr?.active}<span class="muted" data-testid="init-round">round {tr.round}</span>{/if}</div>
  {#each tr?.entries ?? [] as e (e.id)}
    <div class="row entry" class:now={e.id === tr.current} data-testid="init-entry">
      <b class="num">{e.init ?? (e.rolled ? "·" : "–")}</b><span class="grow">{e.name}</span>
      {#if e.init === null && (isGm || mine(e.token))}
        <button class="small" onclick={() => post("roll", { who: e.id })} data-testid="init-roll">Roll</button>{/if}
      {#if isGm}<button class="ghost small" onclick={() => post("remove", { entry: e.id })} title="Remove">✕</button>{/if}
    </div>
  {/each}
  {#if !(tr?.entries ?? []).length}<p class="muted small-text">No one is in initiative.</p>{/if}
  {#if tr?.active && (isGm || myTurn)}
    <div class="row">
      {#if isGm}<button class="ghost small" onclick={() => post("prev")}>Back</button>{/if}
      <button class="small" onclick={() => post("next", { from: tr.current })} data-testid="init-next">{isGm ? "Next turn" : "End my turn"}</button>
      {#if current && (isGm || myTurn)}<button class="ghost small" onclick={() => post("delay", { entry: current.id })}>Delay</button>{/if}
    </div>
  {/if}
  {#if isGm}
    <div class="row">
      {#if notIn.length}<button class="small ghost" onclick={() => post("add", { tokens: notIn.map((t) => t.id) })} data-testid="init-add-all">Add all tokens</button>{/if}
      <button class="small ghost" onclick={() => post("roll", { who: "monsters" })} data-testid="init-roll-monsters">Roll for monsters</button>
    </div>
    <div class="row"><input placeholder="Other entry" bind:value={extra} />
      <button class="small ghost" disabled={!extra.trim()} onclick={() => { post("add", { names: [extra] }); extra = ""; }}>+</button></div>
    <div class="row">
      {#if !tr?.active}<button class="small" disabled={!(tr?.entries ?? []).length} onclick={() => post("start")} data-testid="init-start">Start combat</button>
      {:else}<button class="small ghost" onclick={() => confirm("End combat and clear the tracker?") && post("end")} data-testid="init-end">End combat</button>{/if}
    </div>
  {/if}
  {#if error}<p class="error">{error}</p>{/if}
</div>

<style>
  .init { font-size: 0.9rem; }
  h4 { margin: 0; }
  .entry { gap: 0.4rem; padding: 0.1rem 0.3rem; border-radius: 4px; }
  .entry.now { background: color-mix(in srgb, var(--accent) 25%, transparent); }
  .num { width: 1.8rem; text-align: right; }
  .grow { flex: 1; }
  .small { font-size: 0.8rem; padding: 0.15rem 0.5rem; }
  .small-text { font-size: 0.8rem; }
</style>
