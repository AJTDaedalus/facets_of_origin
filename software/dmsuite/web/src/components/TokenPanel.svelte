<script lang="ts">
  // The selected token (TASKS T2.8): HP, conditions and damage for those allowed; a health word otherwise.
  import { api } from "../lib/api";

  const CONDITIONS = ["blinded", "charmed", "deafened", "frightened", "grappled", "incapacitated", "invisible",
                      "paralyzed", "petrified", "poisoned", "prone", "restrained", "stunned", "unconscious"];
  let { campaign, token, isGm, me, changed }: { campaign: number; token: any; isGm: boolean; me: number;
                                                changed: () => void } = $props();
  let amount = $state(0);
  let error = $state("");
  const mine = $derived(token.controllers?.includes(me));
  const canHurt = $derived(isGm || (mine && token.kind === "pc"));
  const url = $derived(`/api/campaigns/${campaign}/tokens/${token.id}`);

  async function run(f: () => Promise<unknown>) {
    error = "";
    try { await f(); changed(); } catch (e) { error = (e as Error).message; }
  }
  const hit = (sign: number) => run(() => api("POST", `${url}/damage`, { amount: sign * Math.abs(amount) }));
  const patch = (body: object) => run(() => api("PATCH", url, body));
  function toggle(c: string) {
    const now: string[] = token.conditions ?? [];
    patch({ conditions: now.includes(c) ? now.filter((x) => x !== c) : [...now, c] });
  }
</script>

<div class="panel stack tp" data-testid="token-panel">
  <div class="row"><b data-testid="tp-name">{token.name}</b><span class="muted">{token.kind}</span>
    {#if token.hidden}<span class="tag">hidden</span>{/if}{#if token.layer === "gm"}<span class="tag">GM layer</span>{/if}</div>
  {#if token.hp !== undefined && token.hp !== null}
    <div data-testid="tp-hp">HP <b>{token.hp}</b> / {token.hp_max ?? "?"}{#if token.temp_hp} <span class="muted">+{token.temp_hp} temp</span>{/if}
      {#if token.ac !== null && token.ac !== undefined}<span class="muted"> · AC {token.ac}</span>{/if}</div>
  {:else if token.health}
    <div data-testid="tp-health">Looks <b>{token.health}</b></div>
  {/if}
  {#if canHurt && token.hp !== undefined && token.hp !== null}
    <div class="row">
      <input type="number" min="0" bind:value={amount} data-testid="tp-amount" />
      <button class="small" onclick={() => hit(1)} data-testid="tp-damage">Damage</button>
      <button class="small ghost" onclick={() => hit(-1)} data-testid="tp-heal">Heal</button>
    </div>
  {/if}
  {#if (token.conditions ?? []).length}<div class="row">{#each token.conditions as c}<span class="tag">{c}</span>{/each}</div>{/if}
  {#if isGm}
    {#if token.kind !== "pc"}
      <details><summary class="small-text">Conditions</summary>
        <div class="conds">{#each CONDITIONS as c}
          <label class="small-text"><input type="checkbox" checked={(token.conditions ?? []).includes(c)} onchange={() => toggle(c)} /> {c}</label>
        {/each}</div>
      </details>
    {/if}
    <div class="row">
      <button class="small ghost" onclick={() => patch({ hidden: !token.hidden })} data-testid="tp-hide">{token.hidden ? "Reveal" : "Hide"}</button>
      <button class="small ghost" onclick={() => patch({ layer: token.layer === "gm" ? "token" : "gm" })}>{token.layer === "gm" ? "To token layer" : "To GM layer"}</button>
      <button class="small ghost" onclick={() => run(() => api("DELETE", url))} data-testid="tp-delete">Remove</button>
      <button class="small ghost" onclick={() => run(() => api("POST", `/api/campaigns/${campaign}/initiative/add`, { tokens: [token.id] }))}
              data-testid="tp-init">To initiative</button>
    </div>
  {/if}
  {#if error}<p class="error">{error}</p>{/if}
</div>

<style>
  .tp { font-size: 0.9rem; }
  input[type="number"] { width: 4.5rem; }
  .conds { display: grid; grid-template-columns: 1fr 1fr; }
  .small { font-size: 0.8rem; padding: 0.15rem 0.5rem; }
  .small-text { font-size: 0.8rem; }
  .tag { font-size: 0.75rem; border: 1px solid var(--line); border-radius: 4px; padding: 0 0.3rem; }
</style>
