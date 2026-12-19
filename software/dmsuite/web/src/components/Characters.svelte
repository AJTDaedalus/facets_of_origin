<script lang="ts">
  import { api } from "../lib/api";
  import type { Caster, Roller } from "../lib/fmt";
  import NewCharacter from "./NewCharacter.svelte";
  import CharacterSheet from "./CharacterSheet.svelte";

  let { campaign, me, isGm, roll, cast, changes = { n: 0, char: null } }:
    { campaign: number; me: number; isGm: boolean; roll: Roller; cast?: Caster; changes?: { n: number; char: number | null } } = $props();
  type Row = { id: number; name: string; owner: number; classes: string; level: number };
  let rows = $state<Row[]>([]);
  let open = $state<number | null>(null);
  let creating = $state(false);
  let loading = $state(true);
  // on a phone the list folds to the open character, so the sheet starts on the first screen (review S12)
  let listing = $state(false);
  const folded = $derived(!listing && (open !== null || creating));

  async function load() {
    try { rows = await api("GET", `/api/campaigns/${campaign}/characters`); } finally { loading = false; }
  }
  load();
  const canOpen = (row: Row) => isGm || row.owner === me;
</script>

<div class="chars">
  <aside class="stack" class:folded>
    {#if loading}<p class="muted" data-testid="loading">Loading characters…</p>{/if}
    {#each rows as row (row.id)}
      <button class="ghost who" class:on={open === row.id} disabled={!canOpen(row)}
              onclick={() => { open = row.id; creating = false; listing = false; }} data-testid="char-row">
        <b>{row.name}</b><span class="muted">{row.classes}</span>
      </button>
    {/each}
    <button class="new" onclick={() => { creating = true; open = null; listing = false; }} data-testid="char-new">New character</button>
    {#if folded}
      <button class="small ghost switch" aria-expanded="false" onclick={() => (listing = true)} data-testid="char-switch">
        Switch character ({rows.length})</button>
    {/if}
  </aside>
  <section>
    {#if creating}
      <NewCharacter {campaign} onCreated={(id) => { creating = false; open = id; load(); }} />
    {:else if open}
      <CharacterSheet {campaign} id={open} {roll} {cast} {changes} {isGm} {me} onChanged={load} />
    {:else if !loading}
      <p class="muted">{rows.length ? "Pick a character, or make a new one." : "No characters yet. Make one with New character."}</p>
    {/if}
  </section>
</div>

<style>
  .chars { display: grid; grid-template-columns: 220px 1fr; gap: 1rem; }
  .switch { display: none; }
  @media (max-width: 760px) {
    .chars { grid-template-columns: 1fr; }
    .folded .who:not(.on), .folded .new { display: none; }
    .folded .switch { display: block; }
  }
  .who { display: flex; flex-direction: column; align-items: flex-start; text-align: left; }
</style>
