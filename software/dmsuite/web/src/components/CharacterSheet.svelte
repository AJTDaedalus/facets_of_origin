<script lang="ts">
  import { api } from "../lib/api";
  import { DAMAGE_TYPES, signed, type CardKind, type Roller } from "../lib/fmt";

  let { campaign, id, roll, onChanged }: { campaign: number; id: number; roll: Roller; onChanged?: () => void } = $props();
  const ABIL = ["str", "dex", "con", "int", "wis", "cha"];
  const CONDS = ["blinded", "charmed", "deafened", "frightened", "grappled", "incapacitated", "invisible",
                 "paralyzed", "petrified", "poisoned", "prone", "restrained", "stunned", "unconscious"];
  let c = $state<any>(null);
  let error = $state("");
  let newItem = $state("");

  async function load(forId: number) {
    const got = await api("GET", `/api/campaigns/${campaign}/characters/${forId}`);
    if (forId === id) c = got;                     // ignore a late answer for a character no longer shown
  }
  // Switching characters clears the sheet first, so no edit can be made against the old one (review H10).
  $effect(() => { const forId = id; c = null; preview = null; load(forId); });

  const DEFENCES = ["resistances", "immunities", "vulnerabilities"] as const;
  const defence = (sh: any, t: string) => DEFENCES.find((k) => (sh[k] ?? []).includes(t)) ?? "";
  function setDefence(sh: any, t: string, to: string) {
    for (const k of DEFENCES) sh[k] = (sh[k] ?? []).filter((x: string) => x !== t);
    if (to) sh[to] = [...sh[to], t];
  }

  // Edits run one after another, each on the sheet the last one returned (review H11).
  let queue: Promise<void> = Promise.resolve();
  function save(change: (sheet: any) => void) {
    const forId = id;
    queue = queue.then(async () => {
      if (!c || forId !== id) return;
      error = "";
      const sheet = structuredClone($state.snapshot(c.sheet));
      change(sheet);
      try {
        c = await api("PUT", `/api/campaigns/${campaign}/characters/${forId}`, { version: c.version, sheet });
      } catch (err) {
        error = (err as Error).message;
        await load(forId);
      }
    });
    return queue;
  }

  const d = $derived(c?.derived);
  const s = $derived(c?.sheet);
  const r = (expr: string, label: string, kind?: CardKind) => roll(expr, `${s.name}: ${label}`, kind);
  const typed = (a: any) => ({ ...(a.damage_type ? { type: a.damage_type } : {}), ...(a.magical ? { magical: true } : {}) });
  const skillName = (k: string) => k.replace(/-/g, " ");

  // Level-up: preview from the server, then apply with the sheet's version.
  let lvlClass = $state("");
  let preview = $state<any>(null);
  let subclass = $state("");
  let classOptions = $state<{ slug: string; name: string }[]>([]);
  async function startLevel() {
    classOptions = await api("GET", `/api/campaigns/${campaign}/compendium?kind=class&limit=50`);
    lvlClass = s.classes[0].cls;
    await previewLevel();
  }
  async function previewLevel() {
    error = "";
    const sub = subclass ? `&subclass=${encodeURIComponent(subclass)}` : "";
    try { preview = await api("GET", `/api/campaigns/${campaign}/characters/${id}/level-up?cls=${lvlClass}${sub}`); }
    catch (err) { preview = null; error = (err as Error).message; }
  }
  async function applyLevel() {
    error = "";
    try {
      c = await api("POST", `/api/campaigns/${campaign}/characters/${id}/level-up`,
                    { cls: lvlClass, version: c.version, subclass: subclass || null });
      preview = null;
      subclass = "";
      onChanged?.();
    } catch (err) { error = (err as Error).message; }
  }
</script>

{#if c}
  <article class="sheet" data-testid="sheet">
    <header class="row">
      <h3>{s.name}</h3><span class="muted">{d.class_line} · {s.race}</span>
    </header>
    <div class="top row">
      <div class="stat" data-testid="sheet-ac"><span>AC</span><b>{d.ac}</b></div>
      <button class="stat" onclick={() => r(`d20${signed(d.initiative)}`, "initiative", "initiative")}><span>Init</span><b>{signed(d.initiative)}</b></button>
      <div class="stat"><span>Speed</span><b>{d.speed}</b></div>
      <div class="stat"><span>Prof</span><b>{signed(d.pb)}</b></div>
      <div class="stat hp">
        <span>HP</span>
        <div class="row">
          <input type="number" value={s.hp.current} aria-label="Current hit points" data-testid="sheet-hp"
                 onchange={(e) => save((sh) => (sh.hp.current = Number((e.target as HTMLInputElement).value)))} />
          <span>/ {d.max_hp}</span>
        </div>
        <label class="muted">temp <input type="number" min="0" value={s.hp.temp}
          onchange={(e) => save((sh) => (sh.hp.temp = Number((e.target as HTMLInputElement).value)))} /></label>
      </div>
    </div>

    <div class="grid">
      <section>
        <h4>Abilities</h4>
        {#each ABIL as a}
          <div class="line">
            <button class="ghost" onclick={() => r(`d20${signed(d.mods[a])}`, `${a.toUpperCase()} check`, "check")}>
              {a.toUpperCase()} {s.abilities[a]} ({signed(d.mods[a])})</button>
            <button class="ghost small" onclick={() => r(`d20${signed(d.saves[a])}`, `${a.toUpperCase()} save`, "save")}
                    data-testid={`save-${a}`}>save {signed(d.saves[a])}{s.saves.includes(a) ? " ●" : ""}</button>
          </div>
        {/each}
        <p class="muted">Passive Perception {d.passive_perception}</p>
      </section>
      <section>
        <h4>Skills</h4>
        {#each Object.entries(d.skills) as [k, v]}
          <button class="ghost skill" onclick={() => r(`d20${signed(v as number)}`, skillName(k), "check")} data-testid={`skill-${k}`}>
            <span>{skillName(k)}{s.skills[k] && s.skills[k] !== "none" ? " ●" : ""}</span><span>{signed(v as number)}</span>
          </button>
        {/each}
      </section>
      <section>
        <h4>Attacks</h4>
        {#each d.attacks as a}
          <div class="line">
            <span>{a.name}</span>
            <button class="small" onclick={() => roll(`d20${signed(a.to_hit)}`, `${s.name}: ${a.name} attack`, "attack", undefined,
                                                      { damage: [{ expr: a.damage, ...typed(a) }] })} data-testid={`atk-${a.slug}`}>{signed(a.to_hit)}</button>
            <button class="small ghost" onclick={() => roll(a.damage, `${s.name}: ${a.name} damage`, "damage", undefined, typed(a))} data-testid={`dmg-${a.slug}`}>{a.damage} {a.damage_type}</button>
          </div>
        {/each}
        {#if Object.keys(d.spellcasting).length}
          <h4>Spellcasting</h4>
          {#each Object.entries(d.spellcasting) as [cls, sc]}
            <div class="line"><span>{cls}</span><span>DC {(sc as any).save_dc}</span>
              <button class="small" onclick={() => r(`d20${signed((sc as any).attack)}`, "spell attack")}>{signed((sc as any).attack)}</button></div>
          {/each}
          <div class="slots">
            {#each d.slots as max, i}
              <label>L{i + 1}: <input type="number" min="0" max={max} value={s.slots_used[i] ?? 0}
                onchange={(e) => save((sh) => { while (sh.slots_used.length <= i) sh.slots_used.push(0);
                                                  sh.slots_used[i] = Number((e.target as HTMLInputElement).value); })} /> / {max} used</label>
            {/each}
          </div>
        {/if}
        {#if d.pact.slots}
          <div class="slots"><label>Pact (L{d.pact.level}): <input type="number" min="0" max={d.pact.slots} value={s.pact_used}
            onchange={(e) => save((sh) => (sh.pact_used = Number((e.target as HTMLInputElement).value)))} /> / {d.pact.slots} used</label></div>
        {/if}
        <h4>Hit dice</h4>
        {#each Object.entries(d.hit_dice_max) as [die, max]}
          <div class="line"><span>{die}: {(max as number) - (s.hit_dice_used[die] ?? 0)} of {max}</span>
            <button class="small" onclick={() => r(`1${die}${signed(d.mods.con)}`, "hit die")}>roll</button></div>
        {/each}
        <h4>Death saves</h4>
        <!-- rolled from the initiative tracker, which keeps the count (T3.15) -->
        <div class="line" data-testid="sheet-death"><span>✓ {s.death_saves.success} ✗ {s.death_saves.failure}
          {#if s.death_saves.dead}<b>dead</b>{:else if s.death_saves.stable}stable{/if}</span></div>
      </section>
    </div>

    <section>
      <h4>Conditions</h4>
      <div class="conds">
        {#each CONDS as cond}
          <label><input type="checkbox" checked={s.conditions.includes(cond)}
            onchange={(e) => save((sh) => { const on = (e.target as HTMLInputElement).checked;
              sh.conditions = on ? [...sh.conditions, cond] : sh.conditions.filter((x: string) => x !== cond); })} /> {cond}</label>
        {/each}
        <label>exhaustion <input type="number" min="0" max="6" value={s.exhaustion}
          onchange={(e) => save((sh) => (sh.exhaustion = Number((e.target as HTMLInputElement).value)))} /></label>
      </div>
    </section>

    <section>
      <h4>Damage defences</h4>
      <!-- by type (T3.11): applied damage is halved, ignored or doubled to match -->
      <div class="conds" data-testid="sheet-defences">
        {#each DAMAGE_TYPES as t}
          <label>{t} <select value={defence(s, t)} data-testid={`def-${t}`}
            onchange={(e) => save((sh) => setDefence(sh, t, (e.target as HTMLSelectElement).value))}>
            <option value="">normal</option><option value="resistances">resistant</option>
            <option value="immunities">immune</option><option value="vulnerabilities">vulnerable</option></select></label>
        {/each}
      </div>
    </section>

    <section>
      <h4>Inventory</h4>
      {#each s.inventory as it, i}
        <div class="line"><span>{it.qty} × {it.name}</span>
          <button class="small ghost" onclick={() => save((sh) => sh.inventory.splice(i, 1))}>remove</button></div>
      {/each}
      <form class="row" onsubmit={(e) => { e.preventDefault(); if (newItem.trim()) { const n = newItem.trim(); newItem = "";
                                         save((sh) => sh.inventory.push({ name: n, qty: 1, weight: 0, notes: "" })); } }}>
        <input placeholder="Add an item" aria-label="Add an item" bind:value={newItem} /><button class="small">Add</button>
      </form>
      <div class="row">
        {#each ["cp", "sp", "ep", "gp", "pp"] as coin}
          <label>{coin} <input type="number" min="0" value={s.currency[coin] ?? 0} style="width:5rem"
            onchange={(e) => save((sh) => (sh.currency[coin] = Number((e.target as HTMLInputElement).value)))} /></label>
        {/each}
      </div>
    </section>

    <section>
      <h4>Level up</h4>
      {#if s.levels_granted}<p class="ready" data-testid="lvl-granted">The GM has granted {s.levels_granted === 1 ? "a level" : `${s.levels_granted} levels`}.</p>{/if}
      {#if s.xp}<p class="muted" data-testid="lvl-xp">{s.xp} XP</p>{/if}
      {#if !preview}
        <button class="small" onclick={startLevel} data-testid="lvl-start">Level up…</button>
      {:else}
        <div class="row">
          <select bind:value={lvlClass} aria-label="Class for the new level" onchange={() => { subclass = ""; previewLevel(); }} data-testid="lvl-class">
            {#each classOptions as o}<option value={o.slug}>{o.name}</option>{/each}
          </select>
          <span>→ level {preview.new_level}, +{preview.hp_gain} HP{preview.pb_change ? `, proficiency +${preview.pb_change}` : ""}
            {preview.asi ? ", ability score improvement" : ""}</span>
        </div>
        {#if preview.advancement && !preview.advancement.ready}<p class="muted" data-testid="lvl-not-due">{preview.advancement.mode === "xp"
          ? `Not due yet: the next level needs ${preview.advancement.next_xp} XP.` : "The GM hasn't granted a level yet."}</p>{/if}
        {#if preview.features.length}<p class="muted">New: {preview.features.map((f: any) => f.name).join(", ")}</p>{/if}
        {#if preview.needs_subclass}
          <select bind:value={subclass} onchange={previewLevel} aria-label="Subclass" data-testid="lvl-subclass"><option value="">choose a subclass</option>
            {#each preview.subclass_options as o}<option value={o.slug}>{o.name}</option>{/each}</select>
        {/if}
        <div class="row">
          <!-- when the level isn't due, Apply says it's the GM's call (T6.15); the server allows it either way -->
          {#if preview.advancement && !preview.advancement.ready}
            <button class="small" onclick={applyLevel} title="The level isn't due yet; take it only if your GM says so"
                    data-testid="lvl-apply">Apply anyway (GM's say-so)</button>
          {:else}<button class="small primary" onclick={applyLevel} data-testid="lvl-apply">Apply</button>{/if}
          <button class="small ghost" onclick={() => (preview = null)}>Cancel</button>
        </div>
      {/if}
    </section>

    <section>
      <h4>Notes</h4>
      <textarea rows="4" aria-label="Notes" value={s.notes} onchange={(e) => save((sh) => (sh.notes = (e.target as HTMLTextAreaElement).value))}></textarea>
    </section>
    {#if error}<p class="error">{error}</p>{/if}
  </article>
{/if}

<style>
  .sheet { display: flex; flex-direction: column; gap: 0.75rem; }
  .ready { color: var(--verdigris); font-weight: 600; }
  h3, h4 { margin: 0.2rem 0; }
  .top { gap: 0.75rem; }
  .stat { background: var(--panel); border: 1px solid var(--line); border-radius: 8px; padding: 0.4rem 0.7rem;
          display: flex; flex-direction: column; align-items: center; color: var(--text); min-width: 4.5rem; }
  .stat b { font-size: 1.3rem; }
  .hp input { width: 4.5rem; }
  .grid { display: grid; grid-template-columns: repeat(3, 1fr); gap: 1rem; }
  @media (max-width: 860px) { .grid { grid-template-columns: 1fr; } }
  .line { display: flex; gap: 0.4rem; align-items: center; margin-bottom: 0.2rem; flex-wrap: wrap; }
  .skill { width: 100%; display: flex; justify-content: space-between; padding: 0.15rem 0.5rem; margin-bottom: 2px; }
  .slots input, .conds input[type="number"] { width: 3.5rem; }
  .conds { display: grid; grid-template-columns: repeat(auto-fill, minmax(140px, 1fr)); }
  textarea { width: 100%; }
</style>
