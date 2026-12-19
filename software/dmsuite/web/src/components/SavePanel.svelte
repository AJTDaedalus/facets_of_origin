<script lang="ts">
  // Group saves (TASKS T3.13, DECISIONS P3-D9). A GM asks a save of picked tokens or of the tokens a
  // template catches; monsters roll on the server at once. Each player rolls their own PC's save here
  // (the GM can roll for anyone), and the GM applies the damage: in full on a failure, by half on a success.
  import { api } from "../lib/api";
  import { DAMAGE_TYPES } from "../lib/fmt";

  let { campaign, isGm, saves, tokens, templates, scene, changed }:
    { campaign: number; isGm: boolean; saves: any[]; tokens: any[]; templates: any[]; scene: number | null;
      changed: () => void } = $props();

  const ABILITIES = ["str", "dex", "con", "int", "wis", "cha"];
  let error = $state("");
  let asking = $state(false);
  let ability = $state("dex");
  let dc = $state(13);
  let label = $state("");
  let from = $state("");                         // "" picks tokens by hand, else a template id
  let picked = $state<number[]>([]);
  let amount = $state<number | null>(null);
  let dtype = $state("");
  let half = $state(true);
  let mode = $state<Record<string, string>>({});          // per save card (review C14)
  // a picked token or template that has gone is dropped, so Ask doesn't send a stale id (review C14)
  $effect(() => {
    const ids = new Set(tokens.map((t) => t.id)), tids = new Set(templates.map((t) => t.id));
    if (picked.some((x) => !ids.has(x))) picked = picked.filter((x) => ids.has(x));
    if (from && !tids.has(from)) from = "";
  });

  async function run(f: () => Promise<unknown>) {
    error = "";
    try { await f(); changed(); } catch (e) { error = (e as Error).message; }
  }
  const base = () => `/api/campaigns/${campaign}/saves`;
  function ask() {
    const body: Record<string, unknown> = { ability, dc: Number(dc), label, half };
    if (from) { body.template = from; body.scene = scene; } else body.tokens = picked;
    if (amount !== null && amount !== undefined && String(amount) !== "")
      body.damage = { amount: Number(amount), ...(dtype ? { type: dtype } : {}) };
    run(async () => { await api("POST", base(), body); asking = false; picked = []; from = ""; label = ""; amount = null; });
  }
  const rollFor = (sid: string, tid: number) => run(() => api("POST", `${base()}/${sid}/roll`, { token: tid, mode: mode[sid] ?? "normal" }));
  const applyAll = (sid: string) => run(() => api("POST", `${base()}/${sid}/apply`));
  const dismiss = (sid: string) => run(() => api("DELETE", `${base()}/${sid}`));
  const pending = (sv: any) => sv.entries.some((e: any) => e.roll === null);
</script>

<div class="stack saves" data-testid="saves">
  {#if isGm}
    {#if !asking}<button class="small ghost" onclick={() => (asking = true)} data-testid="save-new">Group save…</button>
    {:else}
      <div class="panel stack small-text" data-testid="save-form">
        <div class="row">
          <select bind:value={ability} aria-label="Ability" data-testid="save-ability">{#each ABILITIES as a}<option value={a}>{a.toUpperCase()}</option>{/each}</select>
          <label>DC <input type="number" min="1" max="40" bind:value={dc} size="3" data-testid="save-dc" /></label>
          <input placeholder="what (Fireball)" aria-label="What calls for the save" bind:value={label} data-testid="save-label" />
        </div>
        <div class="row">
          <select bind:value={from} aria-label="Who saves" data-testid="save-from">
            <option value="">tokens I tick</option>
            {#each templates as t (t.id)}<option value={t.id}>the {t.size} ft {t.shape} ({(t.hits ?? []).length})</option>{/each}
          </select>
        </div>
        {#if !from}
          <div class="row wrap">
            {#each tokens as t (t.id)}
              <label><input type="checkbox" checked={picked.includes(t.id)} data-testid="save-pick"
                onchange={(e) => (picked = (e.target as HTMLInputElement).checked ? [...picked, t.id] : picked.filter((x) => x !== t.id))} />
                {t.name}</label>
            {/each}
          </div>
        {/if}
        <div class="row">
          <label>damage <input type="number" min="0" max="10000" bind:value={amount} size="4" data-testid="save-damage" /></label>
          <select bind:value={dtype} aria-label="Damage type"><option value="">untyped</option>{#each DAMAGE_TYPES as t}<option value={t}>{t}</option>{/each}</select>
          <label><input type="checkbox" bind:checked={half} /> half on a success</label>
        </div>
        <div class="row">
          <button class="small" onclick={ask} disabled={!from && !picked.length} data-testid="save-ask">Ask</button>
          <button class="small ghost" onclick={() => (asking = false)}>Cancel</button>
        </div>
      </div>
    {/if}
  {/if}
  {#each saves as sv (sv.id)}
    <div class="panel small-text" data-testid="save-card">
      <div class="row"><b class="grow">{sv.label || "Save"}: {sv.ability.toUpperCase()} DC {sv.dc}</b>
        {#if sv.damage}<span class="muted">{sv.damage.amount}{sv.damage.type ? ` ${sv.damage.type}` : ""}{sv.half ? ", half on a success" : ""}</span>{/if}
      </div>
      {#each sv.entries as e (e.token)}
        <div class="row" data-testid="save-entry" data-name={e.name}>
          <span class="grow">{e.name}</span>
          {#if e.roll}<span class="muted">{e.roll.total}</span>{/if}
          {#if e.success === true}<span class="tag hit" data-testid="save-result">saved</span>
          {:else if e.success === false}<span class="tag bad" data-testid="save-result">failed</span>
          {:else if isGm || e.can_roll}<button class="small" onclick={() => rollFor(sv.id, e.token)} data-testid="save-roll">Roll</button>
          {:else}<span class="muted">waiting</span>{/if}
          {#if e.applied !== null && e.applied !== undefined}<span class="muted" data-testid="save-applied">−{e.applied}</span>{/if}
        </div>
      {/each}
      {#if sv.entries.some((e: any) => e.can_roll) || (isGm && pending(sv))}
        <select class="small" bind:value={mode[sv.id]} aria-label="Roll mode"><option value="normal">normal</option><option value="advantage">advantage</option>
          <option value="disadvantage">disadvantage</option></select>
      {/if}
      {#if isGm}
        <div class="row">
          {#if sv.damage}<button class="small" onclick={() => applyAll(sv.id)} data-testid="save-apply"
                                 disabled={!sv.entries.some((e: any) => e.roll && e.applied === null)}>Apply damage</button>{/if}
          <button class="small ghost" onclick={() => dismiss(sv.id)} data-testid="save-dismiss">Dismiss</button>
        </div>
      {/if}
    </div>
  {/each}
  {#if error}<p class="error">{error}</p>{/if}
</div>

<style>
  .wrap { flex-wrap: wrap; }
  .saves .panel { padding: 0.4rem; }
  .saves > button { align-self: flex-start; }
</style>
