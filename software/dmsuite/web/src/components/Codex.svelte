<script lang="ts">
  import { api } from "../lib/api";
  import { ask } from "../lib/confirm.svelte";
  import { renderCodex } from "../lib/markdown";
  import { tabKeys } from "../lib/tabs";
  import { onDestroy } from "svelte";

  let { campaign, isGm, changes, members = [] }:
    { campaign: number; isGm: boolean; changes: number; members?: { user_id: number; username: string; role: string }[] } = $props();
  // one player at a time (T6.42): a reveal, a secret or a handout for them alone
  const players = $derived(members.filter((m) => m.role === "player" || m.role === "spectator"));
  let one = $state("");
  // "aria (the entry, secret 1), bram (secret 2)"
  function aloneList(e: any): string {
    const by = new Map<number, string[]>();
    const add = (u: number, what: string) => by.set(u, [...(by.get(u) ?? []), what]);
    (e.shown_to ?? []).forEach((u: number) => add(u, "the entry"));
    e.secrets.forEach((s: any, i: number) => (s.shown_to ?? []).forEach((u: number) => add(u, `secret ${i + 1}`)));
    return [...by].map(([u, w]) => `${nameOf(u)} (${w.join(", ")})`).join("; ");
  }
  const nameOf = (uid: number) => members.find((m) => m.user_id === uid)?.username ?? `user ${uid}`;
  type Row = { path: string; title: string; kind: string; revealed?: boolean };
  let rows = $state<Row[]>([]);
  let q = $state("");
  let hits = $state<Row[] | null>(null);
  let entry = $state<any>(null);
  let status = $state<any>(null);
  let error = $state("");
  let view = $state<"entries" | "quests" | "timeline">("entries");
  let quests = $state<any[]>([]);
  let timeline = $state<any[]>([]);
  let imageUrl = $state("");
  let loading = $state(true);

  // Each part loads on its own, so one failure doesn't stop the rest (review Q4).
  async function load() {
    const base = `/api/campaigns/${campaign}`;
    const [r, qs, tl, st] = await Promise.allSettled([
      api("GET", `${base}/codex`), api("GET", `${base}/quests`), api("GET", `${base}/timeline`),
      isGm ? api("GET", `${base}/codex-status`) : Promise.resolve(null)]);
    if (r.status === "fulfilled") rows = r.value;
    if (qs.status === "fulfilled") quests = qs.value;
    if (tl.status === "fulfilled") timeline = tl.value;
    if (st.status === "fulfilled") status = st.value;
    loading = false;
    if (entry) await open(entry.path, false);
  }
  $effect(() => { changes; load(); });

  async function search() {
    hits = q.trim() ? await api("GET", `/api/campaigns/${campaign}/codex-search?q=${encodeURIComponent(q)}`) : null;
  }
  const enc = (path: string) => path.split("/").map(encodeURIComponent).join("/");
  async function open(path: string, report = true) {
    error = "";
    try {
      entry = await api("GET", `/api/campaigns/${campaign}/codex/${enc(path)}`);
      await loadImage();
    } catch (err) { entry = null; if (report) error = (err as Error).message; }
  }
  async function toggle(on: boolean, secret: string | null = null) {
    // hiding from the table also hides it from anyone it was shown to alone (T6.42): say so first (review G6)
    if (!on) {
      const alone = secret === null ? aloneList(entry)
        : (entry.secrets.find((s: any) => s.id === secret)?.shown_to ?? []).map(nameOf).join(", ");
      if (alone && !await ask({ title: secret === null ? "Hide this from everyone?" : "Hide this secret from everyone?",
                                body: `It was also shown alone to ${alone}. Hiding it from the table hides it from them too.`,
                                ok: "Hide from everyone", danger: true })) return;
    }
    await api("POST", `/api/campaigns/${campaign}/codex/${enc(entry.path)}/${on ? "reveal" : "hide"}`, { secret });
    await load();
  }
  async function toggleFor(on: boolean, secret: string | null = null) {
    if (!one) return;
    error = "";
    try {
      await api("POST", `/api/campaigns/${campaign}/codex/${enc(entry.path)}/${on ? "reveal" : "hide"}`, { secret, to: Number(one) });
      await open(entry.path);
    } catch (e) { error = (e as Error).message; }
  }
  async function showToOne() {
    error = "";
    try { await api("POST", `/api/campaigns/${campaign}/handouts/show`, { path: entry.path, to: Number(one) }); }
    catch (e) { error = (e as Error).message; }
  }
  const forOne = $derived(one ? Number(one) : null);
  const oneSees = $derived(!!entry && (entry.revealed || (forOne !== null && (entry.shown_to ?? []).includes(forOne))));
  // Handout images are fetched with the login token, then shown from a local object URL.
  async function showToTable() {
    error = "";
    try { await api("POST", `/api/campaigns/${campaign}/handouts/show`, { path: entry.path }); }
    catch (e) { error = (e as Error).message; }
  }

  // Only the newest request's image is shown, and every object URL is released (review Q3).
  let imageRequest = 0;
  function setImage(url: string) {
    if (imageUrl) URL.revokeObjectURL(imageUrl);
    imageUrl = url;
  }
  async function loadImage() {
    const mine = ++imageRequest;
    setImage("");
    if (!entry?.image) return;
    const res = await fetch(`/api/campaigns/${campaign}/codex-image/${enc(entry.path)}`,
                            { headers: { Authorization: `Bearer ${localStorage.getItem("dmsuite.token") ?? ""}` } });
    if (!res.ok || mine !== imageRequest) return;
    const blob = await res.blob();
    if (mine === imageRequest) setImage(URL.createObjectURL(blob));
  }
  onDestroy(() => setImage(""));

  function follow(e: MouseEvent) {
    const a = (e.target as HTMLElement).closest("a");
    const href = a?.getAttribute("href") ?? "";
    if (href.startsWith("#codex:")) {
      e.preventDefault();
      open(decodeURIComponent(href.slice(7)));
    }
  }
  const html = $derived(entry ? renderCodex(entry.text, entry.links) : "");

  // Print (T5.11): a GM picks the GM version or a players' handout; players print their own view.
  let printVersion = $state<"gm" | "players">("players");
  async function setQuest(path: string, status: string) {
    const base = `/api/campaigns/${campaign}`;
    error = "";
    try { await api("PUT", `${base}/quests`, { path, status: status || null }); quests = await api("GET", `${base}/quests`); }
    catch (err) { error = (err as Error).message; }
  }
  function printOut(by: "paths" | "kind", value: string) {
    const v = isGm ? printVersion : "players";
    const key = by === "paths" ? "path" : "kind";
    window.open(`#/campaign/${campaign}/print?${key}=${encodeURIComponent(value)}&version=${v}`, "_blank", "noopener");
  }
</script>

<div class="codex">
  <aside class="stack">
    <div class="row" role="tablist" aria-label="Codex view" tabindex="-1" onkeydown={tabKeys}>
      {#each ["entries", "quests", "timeline"] as v}
        <button role="tab" id={`codex-tab-${v}`} aria-selected={view === v} aria-controls="codex-list" tabindex={view === v ? 0 : -1}
                onclick={() => (view = v as any)} data-testid={`codex-view-${v}`}>{v}</button>
      {/each}
    </div>
    <div class="stack" id="codex-list" role="tabpanel" aria-labelledby={`codex-tab-${view}`}>
    {#if loading}<p class="muted loading" data-testid="loading">Loading the codex…</p>{/if}
    {#if view === "quests"}
      {#each quests as qu (qu.path)}
        <div class="panel quest" data-testid="quest">
          <button class="ghost row-btn" onclick={() => open(qu.path)}><b>{qu.title}</b><span class="muted" data-testid="quest-status">{qu.status}</span></button>
          {#if isGm}
            <!-- game state, kept by the suite: the book's file isn't written (T7.8) -->
            <select class="small" value={qu.set ? qu.status : ""} aria-label={`Status of ${qu.title}`}
                    onchange={(e) => setQuest(qu.path, (e.target as HTMLSelectElement).value)} data-testid="quest-set">
              <option value="">as the book says</option><option value="open">open</option><option value="done">done</option><option value="failed">failed</option></select>
          {/if}
          {#each qu.clues as c (c.path)}<button class="ghost clue" onclick={() => open(c.path)}>· {c.title}</button>{/each}
        </div>
      {/each}
      {#if !quests.length}<p class="muted">No quests yet.</p>{/if}
    {:else if view === "timeline"}
      {#each timeline as t (t.path)}
        <button class="ghost row-btn" onclick={() => open(t.path)} data-testid="timeline-row"><span>{t.title}</span><span class="muted">{t.label}</span></button>
      {/each}
      {#if !timeline.length}<p class="muted">No dated entries.</p>{/if}
    {:else}
    <input placeholder="Search the codex" aria-label="Search the codex" bind:value={q} oninput={search} data-testid="codex-search" />
    {#each hits ?? rows as row (row.path)}
      <button class="ghost row-btn" onclick={() => open(row.path)} data-testid="codex-row">
        <span>{row.title}</span>
        <span class="muted">{row.kind}{isGm && row.revealed !== undefined ? (row.revealed ? " · shown" : " · hidden") : ""}</span>
      </button>
    {/each}
    {#if hits && !hits.length}<p class="muted" data-testid="codex-no-matches">No matches.</p>{/if}
    {#if !rows.length && !loading}<p class="muted">{isGm ? "No entries in this campaign's book." : "Nothing revealed yet."}</p>{/if}
    {/if}
    </div>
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
      <div class="row printbar">
        {#if isGm}
          <select bind:value={printVersion} aria-label="Version to print" data-testid="print-version">
            <option value="players">Handout (what players see)</option>
            <option value="gm">GM version (secrets marked)</option>
          </select>
        {/if}
        <button class="small ghost" onclick={() => printOut("paths", entry.path)} data-testid="print-entry-btn">Print</button>
        {#if entry.kind}<button class="small ghost" onclick={() => printOut("kind", entry.kind)} data-testid="print-kind-btn">Print every {entry.kind}</button>{/if}
      </div>
      <article class="entry" data-testid="codex-entry">
        {#if isGm}
          <div class="row gm">
            <span class="muted">{entry.revealed ? "Shown to players" : "Hidden from players"}</span>
            <button class="small" onclick={() => toggle(!entry.revealed)} data-testid="codex-toggle">{entry.revealed ? "Hide" : "Reveal"}</button>
            <!-- a secret is named by its first words, not its id (T6.15) -->
            {#each entry.secrets as s, i}
              <button class="small ghost secret-btn" disabled={!entry.revealed} onclick={() => toggle(!s.revealed, s.id)}
                      title={s.first ? `${s.revealed ? "Hide" : "Reveal"} the secret that starts “${s.first}”` : undefined}
                      data-testid={`codex-secret-${s.id}`}>{s.revealed ? "Hide" : "Reveal"} secret {i + 1}{#if s.first}: <i>“{s.first}”</i>{/if}</button>
            {/each}
          </div>
          {#if players.length}
            <div class="row gm one small-text" data-testid="codex-one">
              <label class="row">For one player <select bind:value={one} data-testid="codex-one-who"><option value="">choose…</option>
                {#each players as p (p.user_id)}<option value={String(p.user_id)}>{p.username}</option>{/each}</select></label>
              {#if forOne !== null}
                {#if !entry.revealed}
                  {@const has = (entry.shown_to ?? []).includes(forOne)}
                  <button class="small" onclick={() => toggleFor(!has)} data-testid="codex-one-toggle">{has ? "Hide from them" : "Reveal to them"}</button>
                {/if}
                {#each entry.secrets as s, i}
                  {#if !s.revealed}
                    {@const has = (s.shown_to ?? []).includes(forOne)}
                    <button class="small ghost secret-btn" disabled={!oneSees} onclick={() => toggleFor(!has, s.id)}
                            data-testid={`codex-one-secret-${s.id}`}>{has ? "Hide" : "Show"} secret {i + 1} {has ? "from" : "to"} them</button>
                  {/if}
                {/each}
                {#if entry.image && oneSees}<button class="small" onclick={showToOne} data-testid="codex-one-show">Show them the handout</button>{/if}
              {/if}
            </div>
          {/if}
          {#if (entry.shown_to ?? []).length || entry.secrets.some((s: any) => (s.shown_to ?? []).length)}
            <p class="muted small-text" data-testid="codex-shown-to">Shown alone to:
              {aloneList(entry)}</p>
          {/if}
        {/if}
        <!-- markdown-it with html off: book text is escaped, never run -->
        <!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_static_element_interactions -->
        <div class="md" onclick={follow}>{@html html}</div>
        {#if imageUrl}<img class="handout" src={imageUrl} alt={entry.title} data-testid="codex-image" />
          {#if isGm && entry.revealed}
            <button class="small" onclick={showToTable} data-testid="codex-show">Show to the table</button>{/if}
        {/if}
        {#if entry.backlinks.length}
          {@const back = entry.backlink_titles ?? entry.backlinks.map((b: string) => ({ path: b, title: b }))}
          <p class="muted" data-testid="codex-backlinks">Linked from: {#each back as b, i}<a href={`#codex:${b.path}`} onclick={(e) => { e.preventDefault(); open(b.path); }}>{b.title}</a>{i < back.length - 1 ? ", " : ""}{/each}</p>
        {/if}
      </article>
    {:else if !loading}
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
  .one { border-top: 1px dashed var(--hairline); padding-top: var(--s2); }
  .warn { color: var(--accent); font-size: 0.85rem; }
  .quest { padding: 0.4rem; }
  .clue { display: block; text-align: left; font-size: 0.85rem; padding: 0.1rem 0.5rem; }
  .handout { max-width: 100%; border-radius: 6px; margin-top: 0.5rem; }
  .md :global(a), .entry a { color: var(--accent); }
  .secret-btn { color: var(--arcane); border-color: var(--arcane); max-width: 100%; text-align: left; }
  .secret-btn:disabled { color: var(--muted); border-color: var(--hairline); }
  .md :global(blockquote) { border-left: 3px solid var(--gm); margin: 0.5rem 0; padding-left: 0.75rem; color: var(--arcane); }
</style>
