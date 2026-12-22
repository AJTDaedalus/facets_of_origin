<script lang="ts">
  import { untrack } from "svelte";
  import { api } from "../lib/api";
  import { fight, type Fight } from "../lib/fight.svelte";

  let { campaign }: { campaign: number } = $props();
  type Row = { slug: string; name: string; total_xp?: number; rating?: string; error?: string };
  type Pick = { slug: string; count: number; name?: string };
  let rows = $state<Row[]>([]);
  let slug = $state("");
  let name = $state("");
  let picks = $state<Pick[]>([]);
  let links = $state<string[]>([]);
  let notes = $state("");
  let lootText = $state("");                    // one loot line per line; saved with the encounter (T6.1)
  let partyText = $state("");
  let q = $state("");
  let hits = $state<{ slug: string; name: string; cr?: number }[]>([]);
  let codex = $state<{ path: string; title: string }[]>([]);
  let result = $state<any>(null);
  let error = $state("");
  const now = () => JSON.stringify([slug, name, picks.map((p) => [p.slug, p.count]), links, notes, lootText, partyText]);
  let kept = $state("");                        // the builder as it was opened, saved or cleared, to tell what isn't saved
  const unsaved = () => now() !== kept;

  let loading = $state(true);
  async function load() {
    try {
      rows = await api("GET", `/api/campaigns/${campaign}/encounters`);
      codex = await api("GET", `/api/campaigns/${campaign}/codex`);
    } finally { loading = false; }
  }
  load();
  kept = untrack(now);

  const slugify = (s: string) =>
    s.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 60) || `encounter-${Date.now()}`;
  async function find() {
    hits = q.trim() ? await api("GET", `/api/campaigns/${campaign}/compendium?kind=monster&limit=12&q=${encodeURIComponent(q)}`) : [];
  }
  function add(h: { slug: string; name: string }) {
    const have = picks.find((p) => p.slug === h.slug);
    if (have) have.count += 1;
    else picks.push({ slug: h.slug, count: 1, name: h.name });
  }
  async function open(s: string) {
    error = "";
    try {
      const e = await api("GET", `/api/campaigns/${campaign}/encounters/${s}`);
      slug = s; name = e.name; notes = e.notes; links = e.links; lootText = (e.loot ?? []).join("\n");
      picks = e.monsters.map((m: any) => ({ slug: m.slug, count: m.count, name: m.name }));
      partyText = e.party_override ? e.party_override.join(", ") : "";     // keep a saved override (review N4)
      result = e; kept = now();
    } catch (err) { error = (err as Error).message; }
  }
  async function save() {
    error = "";
    const creating = !slug;
    const s = slug || slugify(name);
    const parts = partyText.split(/[ ,]+/).filter((x) => x.trim() !== "");
    const party = parts.length ? parts.map(Number) : null;
    try {
      await api("PUT", `/api/campaigns/${campaign}/encounters/${s}${creating ? "?create=true" : ""}`,
                { name, monsters: picks.map(({ slug, count }) => ({ slug, count })), party_levels: party, links, notes,
                  loot: lootText.split("\n").map((x) => x.trim()).filter(Boolean) });
      slug = s; kept = now();
      result = await api("GET", `/api/campaigns/${campaign}/encounters/${s}`);
      await load();
    } catch (err) { error = (err as Error).message; }
  }
  // a rolled result opened as a fight (T7.9): a new encounter, with what it couldn't read said
  let from = $state<Fight | null>(null);
  $effect(() => {
    const f = fight.next;
    if (!f) return;
    fight.next = null;
    if (untrack(unsaved) && !confirm("The encounter being built isn't saved. Replace it with this roll?")) return;
    fresh();
    name = f.name; notes = f.text; from = f;
    picks = f.monsters.map((m) => ({ ...m }));
  });
  function fresh() { from = null; slug = ""; name = ""; picks = []; links = []; notes = ""; lootText = ""; partyText = ""; result = null; kept = now(); }
</script>

<div class="enc">
  <aside class="stack">
    {#if loading}<p class="muted" data-testid="loading">Loading encounters…</p>{/if}
    {#each rows as r (r.slug)}
      <button class="ghost row-btn" onclick={() => open(r.slug)} data-testid="enc-row">
        <span>{r.name}</span><span class="muted">{r.error ? "can't read" : `${r.total_xp} XP · ${r.rating}`}</span>
      </button>
    {/each}
    <button onclick={fresh} data-testid="enc-new">New encounter</button>
  </aside>
  <section class="stack">
    {#if from}
      <div class="panel small-text" data-testid="enc-from">
        <p>From the roll: {from.text}</p>
        {#if from.rolled.length}<p class="muted">Rolled {from.rolled.map((r) => `${r.dice}: ${r.total}`).join(", ")}.</p>{/if}
        {#if from.unmatched.length}<p class="warn" data-testid="enc-unmatched">Check these by hand: {from.unmatched.join(", ")}.</p>{/if}
      </div>
    {/if}
    <div class="row">
      <label class="field">Name <input bind:value={name} data-testid="enc-name" /></label>
      <label class="field">Party levels <input placeholder="e.g. 3, 3, 4" bind:value={partyText} aria-describedby="enc-party-hint" data-testid="enc-party" />
        <span class="muted small-text" id="enc-party-hint">Blank: the campaign's characters</span></label>
    </div>
    <div class="row">
      <input placeholder="Add a monster" aria-label="Add a monster" bind:value={q} oninput={find} data-testid="enc-search" />
      {#each hits as h (h.slug)}
        <button class="small ghost" onclick={() => add(h)} data-testid="enc-hit">{h.name}</button>
      {/each}
    </div>
    {#each picks as p, i (p.slug)}
      <div class="row">
        <input type="number" min="1" max="100" bind:value={p.count} style="width:4.5rem" aria-label={`How many: ${p.name ?? p.slug}`} data-testid={`enc-count-${p.slug}`} />
        <span>{p.name ?? p.slug}</span>
        {#if result?.monsters?.find((m: any) => m.slug === p.slug)?.xp_unknown}<span class="error">XP unknown</span>{/if}
        <button class="small ghost" onclick={() => picks.splice(i, 1)}>remove</button>
      </div>
    {/each}
    <label class="stack">Linked codex entries
      <select multiple bind:value={links} size="4" data-testid="enc-links">
        {#each codex as c}<option value={c.path}>{c.title}</option>{/each}
        {#each links.filter((l) => !codex.some((c) => c.path === l)) as missing}
          <option value={missing}>{missing} (not in the book)</option>
        {/each}
      </select>
    </label>
    <label class="field">Notes <textarea rows="3" bind:value={notes}></textarea></label>
    <label class="field">Loot <textarea rows="3" placeholder="One item per line" bind:value={lootText} data-testid="enc-loot"></textarea></label>
    <button class="primary" onclick={save} disabled={!name.trim()} data-testid="enc-save">Save</button>
    {#if result}
      <div class="panel" data-testid="enc-result">
        <b>{result.total_xp} XP</b> against a party of {result.party_levels.length}
        (levels {result.party_levels.join(", ") || "—"}): <b>{result.rating}</b>
        <span class="muted">· {Object.entries(result.budget).map(([k, v]) => `${k} ${v}`).join(", ")}</span>
        {#if result.multiplier !== 1}<div class="muted small-text" data-testid="enc-adjusted">Rated as {result.adjusted_xp} XP (× {result.multiplier} for the
          number of monsters). The party still earns {result.total_xp}.</div>{/if}
      </div>
    {/if}
    {#if error}<p class="error">{error}</p>{/if}
    {#if result?.method?.problem}<p class="warn small-text" data-testid="enc-rules-problem">{result.method.problem}</p>{/if}
    <p class="muted small-print" data-testid="enc-method">{#if result?.method?.kind === "thresholds"}Difficulty uses {result.method.name}, from this campaign's encounter_rules.yaml.
      {:else}Difficulty uses the XP budget per character from the 2024 rules (SRD 5.2.1, CC BY 4.0).{/if}</p>
  </section>
</div>

<style>
  .warn { color: var(--brass); margin: 0; }
  .panel p { margin: 0; }
  .enc { display: grid; grid-template-columns: 240px 1fr; gap: 1rem; }
  @media (max-width: 760px) { .enc { grid-template-columns: 1fr; } }
  .row-btn { display: flex; justify-content: space-between; text-align: left; }
  textarea { width: 100%; }
  .small-print { font-size: 0.75rem; }
</style>
