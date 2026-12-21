<script lang="ts">
  // Group saves (TASKS T3.13, DECISIONS P3-D9). A GM asks a save of picked tokens or of the tokens a
  // template catches; monsters roll on the server at once. Each player rolls their own PC's save here
  // (the GM can roll for anyone), and the GM applies the damage: in full on a failure, by half on a success.
  import { untrack } from "svelte";
  import { api } from "../lib/api";
  import { COVERS, DAMAGE_TYPES, ordinal, type Cover } from "../lib/fmt";

  let { campaign, isGm, saves, tokens, templates, scene, changed, prefill = null }:
    { campaign: number; isGm: boolean; saves: any[]; tokens: any[]; templates: any[]; scene: number | null;
      changed: () => void;
      /** a save from a monster's action (T6.27): ability, dc, label, dice, type, `more` types of damage ({dice, type}),
       *  magical, half, condition, source */
      prefill?: Record<string, any> | null } = $props();
  const CONDITIONS = ["blinded", "charmed", "deafened", "frightened", "grappled", "incapacitated", "invisible",
                      "paralyzed", "petrified", "poisoned", "prone", "restrained", "stunned", "unconscious"];

  const ABILITIES = ["str", "dex", "con", "int", "wis", "cha"];
  let error = $state("");
  let asking = $state(false);
  let ability = $state("dex");
  let dc = $state(13);
  let label = $state("");
  let from = $state("");                         // "" picks tokens by hand, else a template id
  let picked = $state<number[]>([]);
  let amount = $state<string | number | null>(null);         // a number, or dice the server rolls (T6.27)
  let dtype = $state("");
  let more = $state<{ amount: string; type: string }[]>([]);     // the other types a spell deals (review R18), up to three
  let magical = $state(false);                                   // from a spell, for what resists only nonmagical damage
  let half = $state(true);
  let condition = $state("");
  let adv = $state<number[]>([]);
  let cover = $state<Record<number, Cover | "">>({});          // per token, on a Dex save (T6.29)
  let source = $state<{ token: number; action: string; slot?: number } | null>(null);
  let formEl: HTMLElement | undefined = $state();
  $effect(() => {
    const p = prefill;
    if (!p) return;
    untrack(() => {
      ability = p.ability ?? "dex"; dc = p.dc ?? 13; label = p.label ?? ""; amount = p.dice ?? null;
      dtype = p.type ?? ""; magical = !!p.magical;
      more = (p.more ?? []).map((x: any) => ({ amount: x.dice ?? "", type: x.type ?? "" })); half = !!p.half; condition = p.condition ?? ""; source = p.source ?? null;
      picked = []; adv = []; cover = {}; from = ""; asking = true;
      queueMicrotask(() => formEl?.scrollIntoView({ block: "nearest" }));
    });
  });
  function close() { asking = false; source = null; condition = ""; more = []; magical = false; adv = []; cover = {}; }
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
    const dmgs = [{ amount, type: dtype }, ...more].map((x) => ({ n: String(x.amount ?? "").trim(), type: x.type })).filter((x) => x.n)
      .map((x) => ({ ...(/^\d+$/.test(x.n) ? { amount: Number(x.n) } : { dice: x.n }), ...(x.type ? { type: x.type } : {}),
                     ...(magical ? { magical: true } : {}) }));
    if (dmgs.length) body.damage = dmgs.length > 1 ? dmgs : dmgs[0];
    if (condition) body.condition = condition;
    const advIds = adv.filter((x) => from || picked.includes(x));
    if (advIds.length && !from) body.advantage = advIds;
    const covered = Object.entries(cover).filter(([t, c]) => c && picked.includes(Number(t)));
    if (covered.length && !from && ability === "dex") body.cover = Object.fromEntries(covered);
    if (source) body.source = source;
    run(async () => { await api("POST", base(), body); close(); picked = []; from = ""; label = ""; amount = null; });
  }
  const rollFor = (sid: string, tid: number) => run(() => api("POST", `${base()}/${sid}/roll`, { token: tid, mode: mode[sid] ?? "normal" }));
  const applyAll = (sid: string) => run(() => api("POST", `${base()}/${sid}/apply`));
  const resist = (sid: string, tid: number) => run(() => api("POST", `${base()}/${sid}/legendary`, { token: tid }));
  const dismiss = (sid: string) => run(() => api("DELETE", `${base()}/${sid}`));
  // "28 fire", or "13 fire + 12 radiant" for a save with several types; the dice are for GMs
  const burns = (dmg: any) => (dmg.parts ?? [dmg]).map((p: any) =>
    `${p.amount}${p.type ? ` ${p.type}` : ""}${isGm && p.dice ? ` (${p.dice})` : ""}`).join(" + ");
  const pending = (sv: any) => sv.entries.some((e: any) => e.roll === null);
</script>

<div class="stack saves" data-testid="saves">
  {#if isGm}
    {#if !asking}<button class="small ghost" onclick={() => (asking = true)} data-testid="save-new">Group save…</button>
    {:else}
      <div class="panel stack small-text" data-testid="save-form" bind:this={formEl}>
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
              <span class="pick"><label><input type="checkbox" checked={picked.includes(t.id)} data-testid="save-pick" data-name={t.name}
                onchange={(e) => (picked = (e.target as HTMLInputElement).checked ? [...picked, t.id] : picked.filter((x) => x !== t.id))} />
                {t.name}</label>
                {#if picked.includes(t.id)}<label class="adv" title="Advantage on this save (Magic Resistance and the like)">
                  <input type="checkbox" checked={adv.includes(t.id)} data-testid="save-adv" data-name={t.name}
                         onchange={(e) => (adv = (e.target as HTMLInputElement).checked ? [...adv, t.id] : adv.filter((x) => x !== t.id))} /> adv</label>
                  {#if ability === "dex"}<select class="cov" bind:value={cover[t.id]} aria-label={`${t.name}'s cover`} data-testid="save-cover" data-name={t.name}>
                    {#each COVERS as [v, l]}<option value={v}>{l}</option>{/each}</select>{/if}{/if}</span>
            {/each}
          </div>
        {/if}
        <div class="row">
          <label>damage <input type="text" inputmode="text" bind:value={amount} size="6" placeholder="8 or 2d6+3"
                               data-testid="save-damage" /></label>
          <select bind:value={dtype} aria-label="Damage type" data-testid="save-dtype"><option value="">untyped</option>{#each DAMAGE_TYPES as t}<option value={t}>{t}</option>{/each}</select>
          <label><input type="checkbox" bind:checked={half} data-testid="save-half" /> half on a success</label>
        </div>
        {#each more as m, i}
          <div class="row">
            <label>and <input type="text" inputmode="text" bind:value={m.amount} size="6" aria-label={`Damage ${i + 2}`}
                              data-testid={`save-damage-${i + 2}`} /></label>
            <select bind:value={m.type} aria-label={`Damage type ${i + 2}`} data-testid={`save-dtype-${i + 2}`}><option value="">untyped</option>{#each DAMAGE_TYPES as t}<option value={t}>{t}</option>{/each}</select>
          </div>
        {/each}
        {#if more.length < 3 && String(amount ?? "").trim()}
          <button class="small ghost" onclick={() => (more = [...more, { amount: "", type: "" }])} data-testid="save-damage-add">Another damage type</button>
        {/if}
        <div class="row">
          <label>on a failure <select bind:value={condition} data-testid="save-condition"><option value="">no condition</option>
            {#each CONDITIONS as c}<option value={c}>{c}</option>{/each}</select></label>
        </div>
        {#if source}<p class="muted" data-testid="save-source">Asking it uses {source.action.replace(/^spell:/, "")}{source.slot ? ` with a ${ordinal(source.slot)}-level slot` : ""}.</p>{/if}
        <div class="row">
          <button class="small" onclick={ask} disabled={!from && !picked.length} data-testid="save-ask">Ask</button>
          <button class="small ghost" onclick={close}>Cancel</button>
        </div>
      </div>
    {/if}
  {/if}
  {#each saves as sv (sv.id)}
    <div class="panel small-text" data-testid="save-card">
      <div class="row"><b class="grow">{sv.label || "Save"}: {sv.ability.toUpperCase()} DC {sv.dc}</b>
        {#if sv.damage}<span class="muted" data-testid="save-dmg">{burns(sv.damage)}{sv.half ? ", half on a success" : ""}</span>{/if}
        {#if sv.condition}<span class="tag" data-testid="save-cond">{sv.condition} on a failure</span>{/if}
      </div>
      {#each sv.entries as e (e.token)}
        <div class="row" data-testid="save-entry" data-name={e.name}>
          <span class="grow">{e.name}</span>
          {#if e.mode}<span class="muted small-text">{e.mode === "advantage" ? "adv" : "dis"}</span>{/if}
          {#if e.advantage && e.roll === null}<span class="muted small-text">adv</span>{/if}
          {#if e.cover}<span class="muted small-text" data-testid="save-entry-cover">{e.cover === "half" ? "half cover +2" : "¾ cover +5"}</span>{/if}
          {#if e.roll?.auto}<span class="muted" data-testid="save-auto">auto-fail ({e.roll.auto})</span>
          {:else if e.roll}<span class="muted">{e.roll.total}</span>{/if}
          {#if e.lr_used}<span class="tag" title="Legendary Resistance">LR</span>{/if}
          {#if e.success === true}<span class="tag hit" data-testid="save-result">saved</span>
          {:else if e.success === false}<span class="tag bad" data-testid="save-result">failed</span>
          {:else if isGm || e.can_roll}<button class="small" onclick={() => rollFor(sv.id, e.token)} data-testid="save-roll">Roll</button>
          {:else}<span class="muted">waiting</span>{/if}
          {#if isGm && e.lr && e.success === false && (e.applied === null || e.applied === undefined)}
            <button class="small" onclick={() => resist(sv.id, e.token)} data-testid="save-lr"
                    title="Spend a use to turn the failure into a success">Use Legendary Resistance ({e.lr} left)</button>{/if}
          {#if sv.damage && e.applied !== null && e.applied !== undefined}<span class="muted" data-testid="save-applied">−{e.applied}</span>{/if}
          {#if e.condition}<span class="tag" class:bad={e.condition !== "immune"} data-testid="save-took">{e.condition === "immune" ? "immune" : e.condition}</span>{/if}
        </div>
      {/each}
      {#if sv.entries.some((e: any) => e.can_roll) || (isGm && pending(sv))}
        <select class="small" bind:value={mode[sv.id]} aria-label="Roll mode"><option value="normal">normal</option><option value="advantage">advantage</option>
          <option value="disadvantage">disadvantage</option></select>
      {/if}
      {#if isGm}
        <div class="row">
          {#if sv.damage || sv.condition}<button class="small" onclick={() => applyAll(sv.id)} data-testid="save-apply"
                                 disabled={!sv.entries.some((e: any) => e.roll && e.applied === null)}>
            {sv.damage && sv.condition ? "Apply damage and condition" : sv.damage ? "Apply damage" : "Apply condition"}</button>{/if}
          <button class="small ghost" onclick={() => dismiss(sv.id)} data-testid="save-dismiss">Dismiss</button>
        </div>
      {/if}
    </div>
  {/each}
  {#if error}<p class="error">{error}</p>{/if}
</div>

<style>
  .wrap { flex-wrap: wrap; }
  .cov { font-size: var(--fs-sm); padding: 0 0.2rem; }
  .saves .panel { padding: 0.4rem; }
  .saves > button { align-self: flex-start; }
  .pick { display: inline-flex; gap: 0.3rem; align-items: center; margin-right: 0.5rem; }
  .adv { color: var(--muted); }
</style>
