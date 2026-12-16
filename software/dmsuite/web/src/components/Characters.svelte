<script lang="ts">
  import { api } from "../lib/api";
  import type { Roller } from "../lib/fmt";
  import NewCharacter from "./NewCharacter.svelte";
  import CharacterSheet from "./CharacterSheet.svelte";

  let { campaign, me, isGm, roll }: { campaign: number; me: number; isGm: boolean; roll: Roller } = $props();
  type Row = { id: number; name: string; owner: number; classes: string; level: number };
  let rows = $state<Row[]>([]);
  let open = $state<number | null>(null);
  let creating = $state(false);

  async function load() { rows = await api("GET", `/api/campaigns/${campaign}/characters`); }
  load();
  const canOpen = (row: Row) => isGm || row.owner === me;
</script>

<div class="chars">
  <aside class="stack">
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
      <CharacterSheet {campaign} id={open} {roll} onChanged={load} />
    {:else}
      <p class="muted">Pick a character, or make a new one.</p>
    {/if}
  </section>
</div>

<style>
  .chars { display: grid; grid-template-columns: 220px 1fr; gap: 1rem; }
  @media (max-width: 760px) { .chars { grid-template-columns: 1fr; } }
  .who { display: flex; flex-direction: column; align-items: flex-start; text-align: left; }
</style>
