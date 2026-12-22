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
  // a sheet from a file exported here or at another table (T7.14)
  let importError = $state("");
  let importNote = $state("");
  async function importFile(e: Event) {
    const input = e.target as HTMLInputElement, file = input.files?.[0];
    importError = importNote = "";
    if (!file) return;
    try {
      let data: any;
      try { data = JSON.parse(await file.text()); } catch { throw new Error(`${file.name} isn't a character file: it doesn't read as JSON`); }
      const c = await api("POST", `/api/campaigns/${campaign}/characters/import`, data);
      const said: string[] = [];
      if (c.unlinked?.length) said.push(`Not in this campaign's compendium, so kept as text: ${c.unlinked.join(", ")}.`);
      if (c.dropped?.length) said.unshift( `${c.sheet.name} came in without ${c.dropped.join(" or ")}, which the GM gives.`);
      importNote = said.join(" ");
      creating = false; open = c.id; listing = false;
      await load();
    } catch (err) { importError = (err as Error).message; }
    finally { input.value = ""; }                // the same file can be tried again
  }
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
    <label class="new small-text file">Import a character <input type="file" accept=".json,application/json" onchange={importFile} data-testid="char-import" /></label>
    {#if importError}<p class="error small-text" role="alert" data-testid="char-import-error">{importError}</p>{/if}
    {#if importNote}<p class="muted small-text" role="status" data-testid="char-import-note">{importNote}</p>{/if}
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
  .file { display: block; }
  .file input { display: block; max-width: 100%; margin-top: var(--s1); }
  .who { display: flex; flex-direction: column; align-items: flex-start; text-align: left; }
</style>
