<script lang="ts">
  import { api } from "../lib/api";
  import { crLabel, type Roller } from "../lib/fmt";
  import EntryCard from "./EntryCard.svelte";

  let { campaign, roll }: { campaign: number; roll: Roller } = $props();
  type Hit = { kind: string; slug: string; name: string; source: string; cr?: number; level?: number; type?: string };
  let q = $state("");
  let kind = $state("");
  let hits = $state<Hit[]>([]);
  let entry = $state<any>(null);
  let licence = $state("");
  let loading = $state(true);
  let searched = $state("");                         // the words the list on screen answers
  let timer: ReturnType<typeof setTimeout> | undefined;

  let latest = 0;
  async function search() {
    const mine = ++latest;                            // only the newest search's answer is shown
    const params = new URLSearchParams({ q, limit: "60" });
    if (kind) params.set("kind", kind);
    try {
      const result = await api("GET", `/api/campaigns/${campaign}/compendium?${params}`);
      if (mine !== latest) return;
      // a new search clears the entry beside it unless that entry is still in the list (review audit #21)
      if (entry && !result.some((h: Hit) => h.kind === entry.kind && h.slug === entry.slug)) entry = null;
      hits = result; searched = q.trim();
    } finally { if (mine === latest) loading = false; }
  }
  function later() {
    clearTimeout(timer);
    timer = setTimeout(search, 200);
  }
  async function open(h: Hit) {
    entry = await api("GET", `/api/campaigns/${campaign}/compendium/${h.kind}/${h.slug}`);
  }
  api("GET", "/api/compendium/licence").then((r) => (licence = r.text));
  search();
</script>

<div class="comp">
  <section class="stack">
    <div class="row">
      <input placeholder="Search monsters, spells, items, rules…" aria-label="Search the compendium" bind:value={q} oninput={later} data-testid="comp-search" />
      <select bind:value={kind} onchange={search} aria-label="Kind" data-testid="comp-kind">
        <option value="">everything</option>
        {#each ["monster", "spell", "magic-item", "equipment", "condition", "class", "race", "feature", "rule"] as k}
          <option value={k}>{k}</option>
        {/each}
      </select>
    </div>
    {#if loading}<p class="muted" data-testid="loading">Searching…</p>
    {:else if !hits.length}<p class="muted" data-testid="comp-no-matches">No matches{searched ? ` for “${searched}”` : ""}{kind ? ` among ${kind}s` : ""}.</p>{/if}
    <ul class="hits">
      {#each hits as h (h.kind + h.slug)}
        <li><button class="ghost hit" onclick={() => open(h)} data-testid="comp-hit">
          <span>{h.name}</span>
          <span class="muted">{h.kind}{h.cr !== undefined ? ` · CR ${crLabel(h.cr)}` : ""}{h.level !== undefined ? ` · level ${h.level}` : ""}{h.source !== "srd5.1" ? " · homebrew" : ""}</span>
        </button></li>
      {/each}
    </ul>
  </section>
  <section>
    {#if entry}<EntryCard {entry} {roll} {campaign} />{:else if hits.length}<p class="muted">Pick an entry.</p>{/if}
  </section>
</div>
<p class="licence">{licence}</p>

<style>
  .comp { display: grid; grid-template-columns: 320px 1fr; gap: 1rem; }
  @media (max-width: 760px) { .comp { grid-template-columns: 1fr; } }
  .hits { list-style: none; padding: 0; margin: 0; max-height: 60vh; overflow-y: auto; }
  .hit { width: 100%; display: flex; justify-content: space-between; text-align: left; margin-bottom: 2px; }
  .licence { font-size: 0.7rem; color: var(--muted); margin-top: 1rem; }
</style>
