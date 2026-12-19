<script lang="ts">
  // Saved rolls (T6.43): a name, dice, a card kind and a damage type, rolled with one press. The sheet keeps a
  // character's; every member also has their own beside the dice box. The server checks the dice on save.
  import { DAMAGE_TYPES, type CardKind, type Roller } from "../lib/fmt";

  type Macro = { name: string; expr: string; kind?: CardKind; type?: string };
  let { macros, save, roll, prefix = "", tid = "macro", editable = true }:
    { macros: Macro[]; save: (next: Macro[]) => Promise<boolean>; roll: Roller; prefix?: string; tid?: string;
      editable?: boolean } = $props();

  const KINDS: [string, string][] = [["", "plain roll"], ["attack", "attack"], ["damage", "damage"], ["check", "check"], ["save", "save"]];
  let name = $state("");
  let expr = $state("");
  let kind = $state("");
  let type = $state("");
  let open = $state(false);

  function fire(m: Macro) {
    const label = prefix ? `${prefix}: ${m.name}` : m.name;
    roll(m.expr, label, (m.kind || undefined) as CardKind | undefined, undefined, m.type ? { type: m.type } : undefined);
  }
  async function add(e: SubmitEvent) {
    e.preventDefault();
    const m: Macro = { name: name.trim(), expr: expr.replace(/\s+/g, ""), ...(kind ? { kind: kind as CardKind } : {}),
                       ...(kind === "damage" && type ? { type } : {}) };
    if (!m.name || !m.expr) return;
    if (await save([...macros, m])) { name = ""; expr = ""; kind = ""; type = ""; open = false; }
  }
  const drop = (i: number) => save(macros.filter((_, j) => j !== i));
</script>

<div class="macros stack" data-testid={`${tid}s`}>
  {#if macros.length}
    <div class="list">
      {#each macros as m, i (i + m.name)}
        <div class="m row" data-testid={tid}>
          <button class="small fire" onclick={() => fire(m)} title={`${m.expr}${m.type ? ` ${m.type}` : ""}${m.kind ? `, rolled as ${m.kind === "attack" ? "an attack" : `a ${m.kind}`}` : ""}`}
                  data-testid={`${tid}-roll`}><span class="mn">{m.name}</span> <span class="mx tabular">{m.expr}{m.type ? ` ${m.type}` : ""}</span></button>
          {#if editable}<button class="small quiet" onclick={() => drop(i)} aria-label={`Forget ${m.name}`} data-testid={`${tid}-drop`}>✕</button>{/if}
        </div>
      {/each}
    </div>
  {:else}
    <p class="muted small-text">No saved rolls yet.</p>
  {/if}
  {#if editable}
    <details bind:open>
      <summary class="small-text">Save a roll</summary>
      <form class="stack add" onsubmit={add}>
        <div class="row">
          <input class="grow" placeholder="Name, e.g. Sneak Attack" aria-label="Saved roll name" maxlength="60" bind:value={name} data-testid={`${tid}-name`} />
          <input class="dice" placeholder="1d8+3d6" aria-label="Saved roll dice" maxlength="100" bind:value={expr} data-testid={`${tid}-expr`} />
        </div>
        <div class="row">
          <select bind:value={kind} aria-label="Saved roll kind" data-testid={`${tid}-kind`}>
            {#each KINDS as [v, l]}<option value={v}>{l}</option>{/each}</select>
          {#if kind === "damage"}
            <select bind:value={type} aria-label="Damage type" data-testid={`${tid}-type`}><option value="">no type</option>
              {#each DAMAGE_TYPES as t}<option value={t}>{t}</option>{/each}</select>
          {/if}
          <button class="small" disabled={!name.trim() || !expr.trim()} data-testid={`${tid}-save`}>Save</button>
        </div>
      </form>
    </details>
  {/if}
</div>

<style>
  .macros { gap: var(--s2); }
  .list { display: flex; flex-wrap: wrap; gap: var(--s1) var(--s2); }
  .m { gap: 0; flex-wrap: nowrap; }
  .fire { display: inline-flex; gap: 0.35rem; align-items: baseline; }
  .mn { font-weight: 600; }
  .mx { color: var(--muted); font-size: var(--fs-cap); }
  .dice { width: 8rem; }
  .add { gap: var(--s2); margin-top: var(--s2); }
  summary { cursor: pointer; color: var(--brass); }
</style>
