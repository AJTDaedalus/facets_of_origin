<script lang="ts">
  // Sessions and session plans (T4.1–T4.3). GMs see the plan page; players see the list of sessions.
  import { api } from "../lib/api";
  import { renderCodex } from "../lib/markdown";
  import { tabKeys } from "../lib/tabs";
  import SessionRecord from "./SessionRecord.svelte";

  let { campaign, isGm, changes = 0, record = 0 }: { campaign: number; isGm: boolean; changes?: number; record?: number } = $props();
  type Row = { number: number; title: string; status: string; plan?: boolean; date_start?: string | null };
  let rows = $state<Row[]>([]);
  let current = $state<number | null>(null);
  let plan = $state<any>(null);
  let missing = $state(false);
  let editing = $state(false);
  let draft = $state("");
  let newTitle = $state("");
  let error = $state("");
  let busy = $state("");
  let loading = $state(true);
  // what the session page shows: GMs default to the plan, players to their journal (T4.13)
  // (the role arrives with the socket, so the default is derived rather than fixed at load)
  let chosenView = $state<"plan" | "timeline" | "recap" | "journal" | null>(null);
  const view = $derived(chosenView && (isGm || chosenView === "journal" || chosenView === "timeline")
                        ? chosenView : isGm ? "plan" : "journal");

  const TEMPLATE = `---
scenes: []
encounters: []
links: []
---
Notes for the night.

- [ ] Recap last session
`;

  async function load() {
    try { rows = await api("GET", `/api/campaigns/${campaign}/sessions`); }
    catch (err) { error = (err as Error).message; return; }
    finally { loading = false; }
    // coming back to the tab opens the running session, or else the next one planned
    if (current === null && rows.length) {
      const pick = rows.find((r) => r.status === "running") ?? rows.find((r) => r.status === "planned");
      if (pick) await open(pick.number);
    }
  }
  // another GM's tick or a session starting elsewhere: refresh the list, and the open plan unless it's being
  // edited (review S8)
  $effect(() => { changes; load().then(() => { if (current !== null && !editing && plan) reload(current); }); });
  async function reload(n: number) {
    try { const p = await api("GET", `/api/campaigns/${campaign}/sessions/${n}/plan`); if (current === n && !editing) plan = p; }
    catch { /* the next open shows the error */ }
  }

  async function open(n: number) {
    current = n; error = ""; editing = false; plan = null; missing = false;
    if (!isGm) return;
    try {
      const p = await api("GET", `/api/campaigns/${campaign}/sessions/${n}/plan`);
      if (current === n) plan = p;                          // a slower answer for another session is dropped (S9)
    }
    catch (err) {
      if (current !== n) return;
      if ((err as any).status === 404) { missing = true; draft = TEMPLATE; editing = true; }
      else error = (err as Error).message;
    }
  }

  async function create() {
    if (!newTitle.trim()) return;
    error = "";
    try {
      const s = await api("POST", `/api/campaigns/${campaign}/sessions`, { title: newTitle.trim() });
      newTitle = "";
      await load();
      await open(s.number);
    } catch (err) { error = (err as Error).message; }
  }

  async function act(what: "start" | "end") {
    if (current === null) return;
    error = "";
    try { await api("POST", `/api/campaigns/${campaign}/sessions/${current}/${what}`); await load(); }
    catch (err) { error = (err as Error).message; }
  }

  async function savePlan() {
    if (current === null) return;
    error = "";
    try {
      await api("PUT", `/api/campaigns/${campaign}/sessions/${current}/plan`, { text: draft });
      editing = false;
      await open(current);
      await load();
    } catch (err) { error = (err as Error).message; }
  }

  async function tick(box: HTMLInputElement, text: string) {
    if (current === null) return;
    error = "";
    const done = box.checked;
    try {
      await api("POST", `/api/campaigns/${campaign}/sessions/${current}/plan/ticks`, { text, done });
      const item = plan.checklist.find((c: any) => c.text === text);
      if (item) item.done = done;
    } catch (err) { box.checked = !done; error = (err as Error).message; }   // the box shows what's saved (S8)
  }

  // An encounter added straight after Activate waits for the activation, or it read the table before the
  // scene was active and stopped with "activate a scene first" (a flaky step in the Phase 4 exit flow).
  let activating: Promise<unknown> | null = null;
  async function activate(scene: number) {
    error = ""; busy = `scene-${scene}`;
    const p = api("POST", `/api/campaigns/${campaign}/table/activate`, { scene });
    activating = p;
    try { await p; }
    catch (err) { error = (err as Error).message; }
    finally {
      if (activating === p) activating = null;
      if (busy === `scene-${scene}`) busy = "";       // an encounter being added keeps its own button shut
    }
  }

  // Adds each of the encounter's monsters to the active scene, hidden, in a row from the top-left corner.
  async function addToTable(enc: any) {
    error = ""; busy = `enc-${enc.slug}`;
    try {
      if (activating) await activating.catch(() => undefined);
      const t = await api("GET", `/api/campaigns/${campaign}/table`);
      const scene = t.scene;
      if (!scene) throw new Error("activate a scene first");
      const cols = Math.max(1, Math.floor(scene.cols ?? 10));
      let i = 0;
      for (const m of enc.monsters) {
        for (let k = 0; k < m.count; k++, i++) {
          await api("POST", `/api/campaigns/${campaign}/tokens`, {
            scene: scene.id, kind: "monster", monster: m.slug, hidden: true,
            x: (i % cols) + 0.5, y: Math.floor(i / cols) + 0.5,
          });
        }
      }
    } catch (err) { error = (err as Error).message; }
    finally { if (busy === `enc-${enc.slug}`) busy = ""; }
  }

  const TASK = /^\s*[-*+]\s+\[[ xX]\]\s+/;
  // [[links]] in the notes show their entries' titles (T6.15); they aren't followed from the plan
  const notes = $derived(plan ? renderCodex(plan.body.split("\n").filter((l: string) => !TASK.test(l)).join("\n"),
                                            plan.body_links ?? []) : "");
  const row = $derived(rows.find((r) => r.number === current));
</script>

<div class="layout sessions">
  <section class="panel stack list">
    <h3>Sessions</h3>
    {#if loading}<p class="muted" data-testid="loading">Loading sessions…</p>{/if}
    {#each rows as r (r.number)}
      <button class="ghost item" class:active={r.number === current} onclick={() => open(r.number)}
              data-testid="session-row">
        <span>{r.number}. {r.title}</span>
        <span class="tag" data-testid="session-status">{r.status}</span>
      </button>
    {:else}
      {#if !loading}<p class="muted">No sessions yet.</p>{/if}
    {/each}
    {#if isGm}
      <form class="row" onsubmit={(e) => { e.preventDefault(); create(); }}>
        <input placeholder="New session title" aria-label="New session title" bind:value={newTitle} data-testid="session-new-title" />
        <button data-testid="session-create">Add</button>
      </form>
    {/if}
  </section>

  <section class="panel stack plan">
    {#if error}<p class="error" data-testid="session-error">{error}</p>{/if}
    {#if row}
      <div class="row">
        <h3>{row.number}. {plan?.title ?? row.title}</h3>
        <span class="tag">{row.status}</span>
        {#if isGm && row.status === "planned"}<button onclick={() => act("start")} data-testid="session-start">Start session</button>{/if}
        {#if isGm && row.status === "running"}<button onclick={() => act("end")} data-testid="session-end">End session</button>{/if}
        {#if isGm && plan && !editing}<button class="ghost" onclick={() => { draft = plan.text; editing = true; }} data-testid="plan-edit">Edit plan</button>{/if}
      </div>
      <div class="row views" role="tablist" aria-label="Session view" tabindex="-1" onkeydown={tabKeys}>
        {#each (isGm ? ["plan", "timeline", "recap", "journal"] : ["journal", "timeline"]) as v}
          <button role="tab" id={`session-tab-${v}`} aria-selected={view === v} aria-controls="session-pane" tabindex={view === v ? 0 : -1}
                  onclick={() => (chosenView = v as any)} data-testid={`view-${v}`}>
            {v[0].toUpperCase() + v.slice(1)}</button>
        {/each}
      </div>
      <div class="stack" id="session-pane" role="tabpanel" aria-labelledby={`session-tab-${view}`}>
      {#if view !== "plan"}
        {#if !isGm && row.status === "planned"}<p class="muted">Coming up.</p>
        {:else}<SessionRecord {campaign} number={row.number} view={view} {isGm} changes={changes + record} />{/if}
      {:else if !isGm}
        <p class="muted">{row.status === "running" ? "This session is under way." : row.status === "ended" ? "This session has ended." : "Coming up."}</p>
      {:else if editing}
        {#if missing}<p class="muted">This session has no plan yet. It's saved as <code>sessions/{row.number}.md</code> in the campaign folder.</p>{/if}
        <textarea rows="18" bind:value={draft} aria-label="Session plan" data-testid="plan-text"></textarea>
        <div class="row">
          <button onclick={savePlan} data-testid="plan-save">Save plan</button>
          {#if !missing}<button class="ghost" onclick={() => (editing = false)}>Cancel</button>{/if}
        </div>
      {:else if plan}
        {#if plan.problems.length}
          <ul class="problems" data-testid="plan-problems">{#each plan.problems as p}<li>{p}</li>{/each}</ul>
        {/if}
        {#if plan.checklist.length}
          <h4>Checklist</h4>
          <ul class="checklist">
            {#each plan.checklist as c (c.text)}
              <li><label><input type="checkbox" checked={c.done} onchange={(e) => tick(e.currentTarget, c.text)}
                                data-testid="plan-tick" /> {c.text}</label></li>
            {/each}
          </ul>
        {/if}
        {#if plan.scenes.length}
          <h4>Scenes</h4>
          {#each plan.scenes as s}
            <div class="row" data-testid="plan-scene">
              <span>{s.name}</span>
              {#if s.id !== null}
                <button class="small" disabled={busy === `scene-${s.id}`} onclick={() => activate(s.id)} data-testid="plan-activate">Activate</button>
              {:else}<span class="tag">missing</span>{/if}
            </div>
          {/each}
        {/if}
        {#if plan.encounters.length}
          <h4>Encounters</h4>
          {#each plan.encounters as e}
            <div class="row" data-testid="plan-encounter">
              {#if e.missing || e.error}
                <span>{e.slug}</span><span class="tag">{e.missing ? "missing" : "can't be read"}</span>
              {:else}
                <span>{e.name}</span>
                <span class="muted">{e.monsters.map((m: any) => `${m.count}× ${m.name}`).join(", ")}</span>
                <span class="tag">{e.total_xp} XP, {e.rating}</span>
                <button class="small" disabled={busy === `enc-${e.slug}`} onclick={() => addToTable(e)} data-testid="plan-add-encounter">Add to table (hidden)</button>
              {/if}
            </div>
          {/each}
        {/if}
        {#if plan.links.length}
          <h4>People and places</h4>
          {#each plan.links as l}
            <div class="quickref" data-testid="plan-quickref">
              {#if l.path}
                <strong>{l.title}</strong>{#if l.kind}<span class="tag">{l.kind}</span>{/if}
                {#each Object.entries(l.front).filter(([k, v]) => !["kind", "title", "tags", "aliases"].includes(k) && typeof v !== "object") as [k, v]}
                  <span class="muted small-text">{k}: {v}</span>
                {/each}
                {#if l.summary}<p>{l.summary}</p>{/if}
                {#each l.secrets as s}<p class="secret" data-testid="plan-secret">{s}</p>{/each}
              {:else}
                <span>{l.target}</span><span class="tag">missing</span>
              {/if}
            </div>
          {/each}
        {/if}
        <h4>Notes</h4>
        <!-- markdown-it with html off: the plan's text is escaped, never run -->
        <div class="md" data-testid="plan-notes">{@html notes}</div>
      {/if}
      </div>
    {:else}
      {#if !loading}<p class="muted">Pick a session.</p>{/if}
    {/if}
  </section>
</div>

<style>
  .sessions { display: grid; grid-template-columns: 16rem minmax(0, 1fr); gap: 1rem; }
  @media (max-width: 600px) { .sessions { grid-template-columns: minmax(0, 1fr); } }   /* T5.8 */
  .item { display: flex; justify-content: space-between; text-align: left; }
  .item.active { outline: 2px solid var(--accent, #c90); }
  .checklist { list-style: none; padding-left: 0; }
  .problems { color: var(--blood); }
  .quickref { border-left: 3px solid var(--control); padding-left: 0.6rem; margin-bottom: 0.6rem; }
  .secret { background: rgba(160, 40, 40, 0.12); padding: 0.3rem 0.5rem; white-space: pre-wrap; }
  textarea { width: 100%; font-family: monospace; }
  .small-text { margin-left: 0.4rem; }
</style>
