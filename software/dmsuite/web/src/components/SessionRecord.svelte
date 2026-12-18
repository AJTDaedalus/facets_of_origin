<script lang="ts" module>
  // unsaved journal notes, per campaign and session, kept while the player looks at other views (review Q3)
  const drafts = new Map<string, string>();
</script>

<script lang="ts">
  // The session record (T4.13): the timeline for everyone (each sees only what they received), the recap
  // the GM writes and publishes, and each player's own journal with private notes (P4-D8, P4-D9).
  import { api } from "../lib/api";
  import { renderCodex } from "../lib/markdown";

  let { campaign, number, view, isGm, changes = 0 }:
    { campaign: number; number: number; view: "timeline" | "recap" | "journal"; isGm: boolean; changes?: number } = $props();

  let lines = $state<any[]>([]);
  let recap = $state("");
  let published = $state(false);
  let journal = $state<any>(null);
  let notes = $state("");
  let dirty = $state(false);
  const draftKey = $derived(`${campaign}:${number}`);
  let saved = $state("");
  let error = $state("");
  let busy = $state(false);
  // set when the GM types in the recap: a load that comes back afterwards mustn't wipe the text (it did when
  // the first GET of the recap answered after the GM had started typing, and the flow then published nothing)
  let recapTouched = false;

  const base = $derived(`/api/campaigns/${campaign}/sessions/${number}`);
  let seq = 0;
  async function load() {
    const mine = ++seq;
    error = ""; saved = "";
    try {
      if (view === "timeline") {
        const t = await api("GET", `${base}/timeline`);
        if (mine === seq) lines = t.lines;
      } else if (view === "recap") {
        try {
          const r = await api("GET", `${base}/recap`);
          if (mine === seq) { if (!recapTouched) recap = r.text; published = r.published; }
        }
        catch (err) { if ((err as any).status === 404 && mine === seq) { if (!recapTouched) recap = ""; published = false; } else throw err; }
      } else {
        const j = await api("GET", `${base}/journal`);
        if (mine === seq) { journal = j; notes = drafts.get(draftKey) ?? j.notes; dirty = drafts.has(draftKey); }
      }
    } catch (err) { if (mine === seq) error = (err as Error).message; }
  }
  // a new session or view starts clean (review Q4); notes being typed live on in `drafts`. The parent passes
  // `number` from a row that is a new object after every list reload, which re-runs this effect with the
  // same values, so it compares with the last session and view first (it cleared a just-published recap).
  let shown = "";
  $effect(() => {
    const key = `${number}:${view}`;
    if (key === shown) return;
    shown = key;
    journal = null; lines = []; recap = ""; published = false; notes = ""; dirty = false; recapTouched = false;
  });
  $effect(() => { changes; base; view; load(); });

  async function run(fn: () => Promise<void>) {
    if (busy) return;
    busy = true; error = ""; saved = "";
    seq++;                                     // a load already in flight would undo what this does
    try { await fn(); } catch (err) { error = (err as Error).message; } finally { busy = false; }
  }
  const saveRecap = () => run(async () => { await api("PUT", `${base}/recap`, { text: recap }); saved = "Recap saved."; });
  const setPublished = (on: boolean) => run(async () => {
    if (on) await api("PUT", `${base}/recap`, { text: recap });
    published = (await api("POST", `${base}/recap/publish`, { published: on })).published;
    saved = on ? "Published to the players." : "Hidden from the players.";
  });
  const saveNotes = () => run(async () => {
    const key = draftKey, sent = notes;
    await api("PUT", `${base}/journal/notes`, { text: sent });
    if (drafts.get(key) === sent) drafts.delete(key);          // typing during the save stays a draft
    dirty = drafts.has(draftKey); saved = "Notes saved.";
  });
  const clock = (ts: string) => new Date(ts).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  const coins = (c: Record<string, number>) => ["cp", "sp", "ep", "gp", "pp"].filter((k) => c[k]).map((k) => `${c[k]} ${k}`);
</script>

<div class="stack record">
  {#if view === "timeline"}
    {#each lines as l (l.seq)}
      <div class="line" class:private={l.private} data-testid="timeline-line">
        <span class="muted when">{clock(l.ts)}</span><span class="kind">{l.kind}</span><span>{l.text}</span>
      </div>
    {:else}
      <p class="muted">Nothing recorded for this session yet.</p>
    {/each}
  {:else if view === "recap"}
    <p class="muted">Kept as <code>sessions/{number}.recap.md</code>. Players see it once it's published.
      {#if published}<span class="tag" data-testid="recap-published">published</span>{/if}</p>
    <textarea rows="12" bind:value={recap} oninput={() => (recapTouched = true)} data-testid="recap-text"></textarea>
    <div class="row">
      <button disabled={busy} onclick={saveRecap} data-testid="recap-save">Save</button>
      {#if published}<button class="ghost" disabled={busy} onclick={() => setPublished(false)} data-testid="recap-unpublish">Unpublish</button>
      {:else}<button disabled={busy || !recap.trim()} onclick={() => setPublished(true)} data-testid="recap-publish">Save and publish</button>{/if}
    </div>
  {:else if journal}
    {#if journal.recap}
      <h4>Recap</h4>
      <!-- markdown-it with html off: the recap's text is escaped, never run -->
      <div class="md" data-testid="journal-recap">{@html renderCodex(journal.recap, [])}</div>
    {/if}
    {#if journal.time}<p data-testid="journal-time">Time passed: {journal.time}</p>{/if}
    {#if journal.quests.length}
      <h4>Quests</h4>
      {#each journal.quests as q}<div data-testid="journal-quest">{q.title}</div>{/each}
    {/if}
    {#if journal.revealed.length}
      <h4>Learned</h4>
      {#each journal.revealed as r}
        <div data-testid="journal-revealed">{r.handout ? "Handout: " : r.secret ? "A secret about " : ""}{r.title}</div>
      {/each}
    {/if}
    {#if journal.loot.length}
      <h4>Loot</h4>
      {#each journal.loot as l}
        <div data-testid="journal-loot">{l.name}: {[...coins(l.coins), ...l.items.map((i: any) => i.qty > 1 ? `${i.qty} × ${i.name}` : i.name)].join(", ")}</div>
      {/each}
    {/if}
    {#if journal.xp.length || journal.levels.length}
      <h4>Advancement</h4>
      {#each journal.xp as x}<div data-testid="journal-xp">{x.name}: +{x.gained} XP{x.ready ? ", a level is ready" : ""}</div>{/each}
      {#each journal.levels as name}<div data-testid="journal-level">{name}: a new level</div>{/each}
    {/if}
    <h4>My notes</h4>
    <p class="muted small-text">Only you can read these. The GM can't.</p>
    <textarea rows="6" bind:value={notes} oninput={() => { drafts.set(draftKey, notes); dirty = true; }} data-testid="journal-notes"></textarea>
    <div class="row"><button disabled={busy || !dirty} onclick={saveNotes} data-testid="journal-notes-save">Save notes</button></div>
  {/if}
  {#if saved}<p class="muted" data-testid="record-saved">{saved}</p>{/if}
  {#if error}<p class="error" data-testid="record-error">{error}</p>{/if}
</div>

<style>
  .line { display: flex; gap: 0.5rem; align-items: baseline; }
  .line.private { color: var(--gm); }
  .when { min-width: 3.5rem; font-size: 0.8rem; }
  .kind { font-size: 0.7rem; text-transform: uppercase; letter-spacing: 0.05em; color: var(--muted); min-width: 4rem; }
  .tag { font-size: 0.75rem; border: 1px solid var(--line); border-radius: 4px; padding: 0 0.3rem; }
  textarea { width: 100%; }
  .small-text { font-size: 0.85em; }
</style>
