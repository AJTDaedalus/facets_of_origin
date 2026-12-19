<script lang="ts">
  import { api } from "../lib/api";
  import type { Caster, Roller } from "../lib/fmt";
  import NewCharacter from "./NewCharacter.svelte";
  import CharacterSheet from "./CharacterSheet.svelte";

  let { campaign, me, isGm, roll, cast, changes = 0 }:
    { campaign: number; me: number; isGm: boolean; roll: Roller; cast?: Caster; changes?: number } = $props();
  type Row = { id: number; name: string; owner: number; classes: string; level: number };
  let rows = $state<Row[]>([]);
  let open = $state<number | null>(null);
  let creating = $state(false);
  let loading = $state(true);

  async function load() {
    try { rows = await api("GET", `/api/campaigns/${campaign}/characters`); } finally { loading = false; }
  }
  load();
  const canOpen = (row: Row) => isGm || row.owner === me;
</script>

<div class="chars">
  <aside class="stack">
    {#if loading}<p class="muted" data-testid="loading">Loading characters…</p>{/if}
    {#each rows as row (row.id)}
      <button class="ghost who" disabled={!canOpen(row)} onclick={() => { open = row.id; creating = false; }} data-testid="char-row">
        <b>{row.name}</b><span class="muted">{row.classes}</span>
      </button>
    {/each}
    <button onclick={() => { creating = true; open = null; }} data-testid="char-new">New character</button>
  </aside>
  <section>
    {#if creating}
      <NewCharacter {campaign} onCreated={(id) => { creating = false; open = id; load(); }} />
    {:else if open}
      <CharacterSheet {campaign} id={open} {roll} {cast} {changes} {isGm} onChanged={load} />
    {:else if !loading}
      <p class="muted">{rows.length ? "Pick a character, or make a new one." : "No characters yet. Make one with New character."}</p>
    {/if}
  </section>
</div>

<style>
  .chars { display: grid; grid-template-columns: 220px 1fr; gap: 1rem; }
  @media (max-width: 760px) { .chars { grid-template-columns: 1fr; } }
  .who { display: flex; flex-direction: column; align-items: flex-start; text-align: left; }
</style>
