<script lang="ts">
  import { api } from "../lib/api";
  import { renderCodex } from "../lib/markdown";

  let { campaign, isGm, changes }: { campaign: number; isGm: boolean; changes: number } = $props();
  type Row = { path: string; title: string; kind: string; revealed?: boolean };
  let rows = $state<Row[]>([]);
  let q = $state("");
  let hits = $state<Row[] | null>(null);
  let entry = $state<any>(null);
  let status = $state<any>(null);
  let error = $state("");

  async function load() {
    rows = await api("GET", `/api/campaigns/${campaign}/codex`);
    if (entry) await open(entry.path, false);
    if (isGm) status = await api("GET", `/api/campaigns/${campaign}/codex-status`);
  }
  $effect(() => { changes; load(); });

  async function search() {
    hits = q.trim() ? await api("GET", `/api/campaigns/${campaign}/codex-search?q=${encodeURIComponent(q)}`) : null;
  }
  const enc = (path: string) => path.split("/").map(encodeURIComponent).join("/");
  async function open(path: string, report = true) {
    error = "";
    try { entry = await api("GET", `/api/campaigns/${campaign}/codex/${enc(path)}`); }
    catch (err) { entry = null; if (report) error = (err as Error).message; }
  }
  async function toggle(on: boolean, secret: string | null = null) {
    await api("POST", `/api/campaigns/${campaign}/codex/${enc(entry.path)}/${on ? "reveal" : "hide"}`, { secret });
    await load();
  }
  function follow(e: MouseEvent) {
    const a = (e.target as HTMLElement).closest("a");
    const href = a?.getAttribute("href") ?? "";
    if (href.startsWith("#codex:")) {
      e.preventDefault();
      open(decodeURIComponent(href.slice(7)));
    }
  }
  const html = $derived(entry ? renderCodex(entry.text, entry.links) : "");
</script>

<div class="codex">
  <aside class="stack">
    <input placeholder="Search the codex" bind:value={q} oninput={search} data-testid="codex-search" />
    {#each hits ?? rows as row (row.path)}
      <button class="ghost row-btn" onclick={() => open(row.path)} data-testid="codex-row">
        <span>{row.title}</span>
        <span class="muted">{row.kind}{isGm && row.revealed !== undefined ? (row.revealed ? " · shown" : " · hidden") : ""}</span>
      </button>
    {/each}
    {#if !rows.length}<p class="muted">{isGm ? "No entries in this campaign's book." : "Nothing revealed yet."}</p>{/if}
    {#if isGm && status && (status.broken_links.length || status.cleared_reveals.length || status.problems.length)}
      <div class="panel warn">
        {#each status.broken_links as [src, t]}<p>Broken link in {src}: [[{t}]]</p>{/each}
        {#each status.cleared_reveals as p}<p>An entry left the book, so its reveal was cleared: {p}</p>{/each}
        {#each status.problems as p}<p>{p}</p>{/each}
      </div>
    {/if}
  </aside>
  <section>
    {#if entry}
      <article class="entry" data-testid="codex-entry">
        {#if isGm}
          <div class="row gm">
            <span class="muted">{entry.revealed ? "Shown to players" : "Hidden from players"}</span>
            <button class="small" onclick={() => toggle(!entry.revealed)} data-testid="codex-toggle">{entry.revealed ? "Hide" : "Reveal"}</button>
            {#each entry.secrets as s}
              <button class="small ghost" disabled={!entry.revealed} onclick={() => toggle(!s.revealed, s.id)}
                      data-testid={`codex-secret-${s.id}`}>{s.revealed ? "Hide" : "Reveal"} secret {s.id}</button>
            {/each}
          </div>
        {/if}
        <!-- markdown-it with html off: book text is escaped, never run -->
        <!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_static_element_interactions -->
        <div class="md" onclick={follow}>{@html html}</div>
        {#if entry.backlinks.length}
          <p class="muted">Linked from: {#each entry.backlinks as b, i}<a href={`#codex:${b}`} onclick={(e) => { e.preventDefault(); open(b); }}>{b}</a>{i < entry.backlinks.length - 1 ? ", " : ""}{/each}</p>
        {/if}
      </article>
    {:else}
      <p class="muted">Pick an entry.</p>
    {/if}
    {#if error}<p class="error">{error}</p>{/if}
  </section>
</div>

<style>
  .codex { display: grid; grid-template-columns: 260px 1fr; gap: 1rem; }
  @media (max-width: 760px) { .codex { grid-template-columns: 1fr; } }
  .row-btn { display: flex; justify-content: space-between; text-align: left; }
  .entry { background: var(--panel); border: 1px solid var(--line); border-radius: 10px; padding: 1rem 1.25rem; }
  .gm { margin-bottom: 0.5rem; }
  .small { font-size: 0.8rem; padding: 0.15rem 0.5rem; }
  .warn { color: var(--accent); font-size: 0.85rem; }
  .md :global(a) { color: var(--accent); }
  .md :global(blockquote) { border-left: 3px solid var(--gm); margin: 0.5rem 0; padding-left: 0.75rem; color: #c9bff0; }
</style>
