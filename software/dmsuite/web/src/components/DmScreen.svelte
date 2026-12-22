<script lang="ts">
  // The DM screen (T4.6): rules for everyone; roll tables, name lists, and the date, time and weather for GMs.
  import { api } from "../lib/api";
  import { renderCodex } from "../lib/markdown";
  import { tabKeys } from "../lib/tabs";
  import { fight } from "../lib/fight.svelte";
  import Travel from "./Travel.svelte";

  let { campaign, isGm, today = null, weather = null, weatherTable = null, showBuilder }:
    { campaign: number; isGm: boolean; today?: any; weather?: string | null; weatherTable?: string | null; showBuilder?: () => void } = $props();

  type Section = { kind: string; slug: string; name: string; parent: string | null; source: string };
  type Tbl = { id: string; name: string; source: string; die: string; rows: number; ok: boolean; problems: string[];
               secret?: boolean };
  let pane = $state<"rules" | "tables" | "names" | "today">("rules");
  let q = $state("");
  let sections = $state<Section[]>([]);
  let attribution = $state("");
  let open = $state<any>(null);
  let tq = $state("");
  let tables = $state<Tbl[]>([]);
  let showRoll = $state(false);
  let last = $state<any>(null);
  let weatherText = $state("");
  let error = $state("");

  async function findRules() {
    try {
      const r = await api("GET", `/api/rules?campaign=${campaign}&q=${encodeURIComponent(q)}`);
      sections = r.sections; attribution = r.attribution;
    } catch (err) { error = (err as Error).message; }
  }
  async function openRule(s: Section) {
    try { open = await api("GET", `/api/rules/${s.kind}/${s.slug}?campaign=${campaign}`); } catch (err) { error = (err as Error).message; }
  }
  // the Names pane keeps its own list, so a search in Tables doesn't empty it (review R8)
  let names = $state<Tbl[]>([]);
  async function loadTables() {
    if (!isGm) return;
    try { tables = await api("GET", `/api/campaigns/${campaign}/rolltables?q=${encodeURIComponent(tq)}`); }
    catch (err) { error = (err as Error).message; }
  }
  async function loadNames() {
    try { names = (await api("GET", `/api/campaigns/${campaign}/rolltables?q=names`))
                    .filter((t: Tbl) => t.id.startsWith("pack/names/") && t.ok); }
    catch (err) { error = (err as Error).message; }
  }
  $effect(() => { if (isGm && pane === "names") loadNames(); });
  $effect(() => { q; const h = setTimeout(findRules, 200); return () => clearTimeout(h); });
  $effect(() => { tq; isGm; const h = setTimeout(loadTables, 200); return () => clearTimeout(h); });

  async function roll(id: string, show = showRoll) {
    error = "";
    try { last = await api("POST", `/api/campaigns/${campaign}/rolltables/roll`, { id, show }); }
    catch (err) { error = (err as Error).message; }
  }
  // a result that names monsters, opened in the encounter builder (T7.9)
  async function openFight(name: string, text: string) {
    error = "";
    try {
      const r = await api("POST", `/api/campaigns/${campaign}/encounters/read`, { text });
      if (!r.monsters.length) { error = "no monster in the compendium is named in that result"; return; }
      fight.next = { ...r, name, text };
      showBuilder?.();
    } catch (err) { error = (err as Error).message; }
  }
  async function showLast() {
    if (!last || last.shown) return;
    try { await api("POST", `/api/campaigns/${campaign}/rolltables/show`, { seq: last.seq }); last = { ...last, shown: true }; }
    catch (err) { error = (err as Error).message; }
  }
  async function advance(body: Record<string, number>) {
    error = "";
    try { await api("POST", `/api/campaigns/${campaign}/calendar/advance`, body); }
    catch (err) { error = (err as Error).message; }
  }
  async function setWeather(body: Record<string, unknown>) {
    error = "";
    try { await api("POST", `/api/campaigns/${campaign}/weather`, body); weatherText = ""; }
    catch (err) { error = (err as Error).message; }
  }

  // the clock by a typed amount, and timers on it (T6.41)
  const UNITS: Record<string, number> = { min: 1, h: 60, days: 24 * 60 };
  let byN = $state(5);
  let byUnit = $state("min");
  function advanceBy() {
    const n = Math.round(Number(byN));
    if (!Number.isFinite(n) || n === 0) { error = "advance by some time"; return; }
    advance({ minutes: n * UNITS[byUnit] });
  }
  type Timer = { id: string; label: string; left: number; token: number | null; condition: string | null; tell: boolean; lifts?: boolean | null };
  let timers = $state<Timer[]>([]);
  let tLabel = $state("");
  let tN = $state(1);
  let tUnit = $state("h");
  let tTell = $state(false);
  async function loadTimers() {
    if (!isGm) return;
    try { timers = await api("GET", `/api/campaigns/${campaign}/timers`); } catch { /* keep the old list */ }
  }
  $effect(() => { today; if (isGm && pane === "today") loadTimers(); });
  async function addTimer(e: SubmitEvent) {
    e.preventDefault();
    error = "";
    try {
      await api("POST", `/api/campaigns/${campaign}/timers`, { label: tLabel.trim(), minutes: Math.round(Number(tN) * UNITS[tUnit]), tell: tTell });
      tLabel = ""; tTell = false;
      await loadTimers();
    } catch (err) { error = (err as Error).message; }
  }
  async function dropTimer(t: Timer) {
    error = "";
    try { await api("DELETE", `/api/campaigns/${campaign}/timers/${t.id}`); await loadTimers(); }
    catch (err) { error = (err as Error).message; }
  }
  function span(min: number): string {
    if (min <= 0) return "now";
    const d = Math.floor(min / 1440), h = Math.floor((min % 1440) / 60), m = min % 60;
    return [d ? `${d} d` : "", h ? `${h} h` : "", m ? `${m} min` : ""].filter(Boolean).join(" ");
  }

  const html = $derived(open ? renderCodex(open.text, []) : "");
</script>

<div class="panel stack screen" data-testid="dm-screen">
  <div class="row panes" role="tablist" aria-label="Screen" tabindex="-1" onkeydown={tabKeys}>
    <button role="tab" id="screen-tab-rules" aria-selected={pane === "rules"} aria-controls="screen-pane" tabindex={pane === "rules" ? 0 : -1}
            onclick={() => (pane = "rules")} data-testid="screen-rules">Rules</button>
    {#if isGm}
      <button role="tab" id="screen-tab-tables" aria-selected={pane === "tables"} aria-controls="screen-pane" tabindex={pane === "tables" ? 0 : -1}
            onclick={() => (pane = "tables")} data-testid="screen-tables">Tables</button>
      <button role="tab" id="screen-tab-names" aria-selected={pane === "names"} aria-controls="screen-pane" tabindex={pane === "names" ? 0 : -1}
            onclick={() => (pane = "names")} data-testid="screen-names">Names</button>
      <button role="tab" id="screen-tab-today" aria-selected={pane === "today"} aria-controls="screen-pane" tabindex={pane === "today" ? 0 : -1}
            onclick={() => (pane = "today")} data-testid="screen-today">Today</button>
    {/if}
  </div>
  {#if error}<p class="error">{error}</p>{/if}

  <div class="stack" id="screen-pane" role="tabpanel" aria-labelledby={`screen-tab-${pane}`}>
  {#if pane === "rules"}
    {#if open}
      <div class="row"><strong>{open.name}</strong>{#if open.source !== "srd"}<span class="tag">{open.source}</span>{/if}<button class="ghost small" onclick={() => (open = null)}>Back</button></div>
      <!-- markdown-it with html off: SRD text is escaped, never run -->
      <div class="md scroll" data-testid="rule-text">{@html html}</div>
      {#if isGm}{#each open.tables as t}
        <button class="small" onclick={() => roll(t.id, false)} data-testid="rule-table-roll">Roll {t.name}</button>
      {/each}{/if}
    {:else}
      <input placeholder="Search the rules" aria-label="Search the rules" bind:value={q} data-testid="rules-search" />
      <div class="scroll">
        {#each sections.slice(0, 80) as s (s.kind + s.slug)}
          <button class="ghost item" onclick={() => openRule(s)} data-testid="rule-row">
            {s.name}{#if s.kind === "condition"}<span class="tag">condition</span>{/if}{#if s.source !== "srd"}<span class="tag" data-testid="rule-pack">{s.source}</span>{/if}
          </button>
        {/each}
      </div>
      <p class="muted tiny">SRD 5.1, CC BY 4.0{sections.some((s) => s.source !== "srd") ? ", with this campaign's own" : ""}</p>
    {/if}
  {:else if pane === "tables"}
    <input placeholder="Find a table" aria-label="Find a table" bind:value={tq} data-testid="tables-search" />
    <label class="row"><input type="checkbox" bind:checked={showRoll} data-testid="table-show" /> show to the table</label>
    <div class="scroll">
      {#each tables as t (t.id)}
        <div class="row item" data-testid="table-row">
          <span title={t.id}>{t.name}</span><span class="tag">{t.source}</span>
          {#if t.secret}<span class="tag" title="inside a secret block in the book">secret</span>{/if}
          {#if t.ok}<button class="small" onclick={() => roll(t.id)} data-testid="table-roll">{t.die}</button>
          {:else}<span class="tag" title={t.problems.join("; ")}>can't roll</span>{/if}
        </div>
      {/each}
    </div>
  {:else if pane === "names"}
    {#each names as t (t.id)}
      <button class="small" onclick={() => roll(t.id, false)} data-testid="name-roll">{t.name}</button>
    {:else}
      <p class="muted">Put name lists in the campaign folder's <code>tables/names/</code>.</p>
    {/each}
  {:else if pane === "today"}
    {#if today}<p data-testid="screen-date">{today.weekday}, {today.label}, {today.time}</p>{/if}
    <div class="row">
      <button class="small" onclick={() => advance({ minutes: 1 })} data-testid="time-1m">+1 min</button>
      <button class="small" onclick={() => advance({ minutes: 10 })} data-testid="time-10m">+10 min</button>
      <button class="small" onclick={() => advance({ hours: 1 })} data-testid="time-1h">+1 hour</button>
      <button class="small" onclick={() => advance({ hours: 8 })} data-testid="time-8h">+8 hours</button>
      <button class="small" onclick={() => advance({ days: 1 })} data-testid="time-1d">+1 day</button>
    </div>
    <form class="row" onsubmit={(e) => { e.preventDefault(); advanceBy(); }}>
      <label class="row small-text">Advance by <input class="num" type="number" min="-9999" max="9999" bind:value={byN} data-testid="time-n" /></label>
      <select bind:value={byUnit} aria-label="Unit of time" data-testid="time-unit">
        <option value="min">minutes</option><option value="h">hours</option><option value="days">days</option></select>
      <button class="small" data-testid="time-by">Advance</button>
    </form>
    <Travel {campaign} {today} {openFight} />
    <section class="timers stack" aria-labelledby="timers-h" data-testid="timers">
      <h4 id="timers-h">Timers</h4>
      {#each timers as t (t.id)}
        <div class="row timer" data-testid="timer">
          <span class="grow">{t.label}{#if t.tell}<span class="tag" title="The table is told when it ends">table</span>{/if}{#if t.lifts === false}<span class="tag" title="The condition was already on, so this timer won't take it off">stays</span>{/if}</span>
          <span class="tabular left" data-testid="timer-left">{span(t.left)} left</span>
          <button class="small quiet" onclick={() => dropTimer(t)} aria-label={`Drop the timer ${t.label}`}>✕</button>
        </div>
      {:else}
        <p class="muted small-text">None running. A timer ends when the clock passes it, by hand or by a rest.</p>
      {/each}
      <form class="stack add-timer" onsubmit={addTimer}>
        <input placeholder="What runs out, e.g. Torch" aria-label="Timer name" maxlength="80" bind:value={tLabel} data-testid="timer-label" />
        <div class="row">
        <input class="num" type="number" min="1" aria-label="Timer length" bind:value={tN} data-testid="timer-n" />
        <select bind:value={tUnit} aria-label="Timer unit" data-testid="timer-unit">
          <option value="min">min</option><option value="h">hours</option><option value="days">days</option></select>
        <label class="row small-text" title="Tell the table when it ends, not only the GM"><input type="checkbox" bind:checked={tTell} /> tell the table</label>
        <button class="small" disabled={!tLabel.trim()} data-testid="timer-add">Start</button>
        </div>
      </form>
    </section>
    <p>Weather: <span data-testid="screen-weather">{weather ?? "not set"}</span></p>
    <form class="row" onsubmit={(e) => { e.preventDefault(); if (weatherText.trim()) setWeather({ text: weatherText.trim() }); }}>
      <input placeholder="Set the weather" aria-label="Set the weather" bind:value={weatherText} data-testid="weather-input" />
      <button class="small" data-testid="weather-set">Set</button>
    </form>
    <div class="row">
      {#if weatherTable}<button class="small" onclick={() => setWeather({ roll: true })} data-testid="weather-roll">Roll {weatherTable}</button>{/if}
      <button class="small ghost" onclick={() => setWeather({ clear: true })}>Clear</button>
    </div>
  {/if}
  </div>

  {#if isGm && last}
    <div class="result" data-testid="table-result">
      <strong>{last.table}</strong>{#if last.roll !== null} ({last.roll}){/if}: <span data-testid="table-result-text">{last.text}</span>
      {#if !last.shown}<span class="tag">secret</span>
        <button class="small" onclick={showLast} data-testid="table-show-last">Show to the table</button>{/if}
      <button class="small ghost" onclick={() => openFight(last.table, last.text)} data-testid="table-fight">Open as a fight</button>
      {#each last.problems as p}<p class="error tiny">{p}</p>{/each}
    </div>
  {/if}
</div>

<style>
  .screen { max-height: 60vh; overflow-y: auto; flex: none; }   /* a long Today pane scrolls instead of running under the next panel */
  .scroll { overflow-y: auto; max-height: 36vh; display: flex; flex-direction: column; gap: 0.2rem; }
  .item { text-align: left; justify-content: space-between; }
  .panes button { font-size: 0.8rem; padding: 0.15rem 0.45rem; }
  .tag { margin-left: 0.3rem; }
  .tiny { font-size: 0.75rem; }
  .result { border-left: 3px solid var(--accent); padding-left: 0.4rem; }
  .num { width: 4.6rem; }
  .timers { gap: var(--s2); border-top: 1px solid var(--hairline); padding-top: var(--s2); }
  .timers h4 { margin: 0; }
  .timer { gap: var(--s2); }
  .add-timer { gap: var(--s1); }
  .left { color: var(--brass); font-size: var(--fs-sm); }
</style>
