<script lang="ts">
  import { api, token } from "../lib/api";
  import { Table, type TableEvent } from "../lib/table";
  import { takesMode, type AttackDamage, type CardKind } from "../lib/fmt";
  import Compendium from "../components/Compendium.svelte";
  import Characters from "../components/Characters.svelte";
  import Codex from "../components/Codex.svelte";
  import Encounters from "../components/Encounters.svelte";
  import Sessions from "../components/Sessions.svelte";
  import DmScreen from "../components/DmScreen.svelte";
  import Party from "../components/Party.svelte";
  import RestPrompt from "../components/RestPrompt.svelte";
  import AudioPlayer from "../components/AudioPlayer.svelte";
  import AudioPanel from "../components/AudioPanel.svelte";
  import MapView from "../components/MapView.svelte";

  let { id }: { id: number } = $props();
  type Member = { user_id: number; username: string; role: string };
  let title = $state("");
  let role = $state("");
  let members = $state<Member[]>([]);
  let events = $state<TableEvent[]>([]);
  let status = $state("connecting");
  let text = $state("");
  let toGm = $state(false);
  let expr = $state("d20");
  let label = $state("");
  let secret = $state(false);
  let error = $state("");
  let inviteRole = $state("player");
  let tab = $state<"table" | "sessions" | "characters" | "party" | "codex" | "encounters" | "compendium">("table");
  let partyChanges = $state(0);
  let recordChanges = $state(0);
  let sessionChanges = $state(0);
  let codexChanges = $state(0);
  let tableChanges = $state(0);
  let audioChanges = $state(0);
  let mapChanges = $state(0);
  let lastPoint = $state<any>(null);
  const sendTable = (m: Record<string, unknown>) => table ? table.send(m) : Promise.reject("not connected");
  // Event types drawn in the log; table events only update the map (DECISIONS P2-D2).
  const LOGGED = new Set(["chat", "roll", "codex.revealed", "time.advanced", "scene.changed", "initiative.changed", "note",
                                "session.started", "session.ended", "rolltable.rolled", "weather.changed",
                                "rest.taken", "rest.hit_die", "rest.finished", "loot.awarded", "xp.awarded", "level.granted", "recap.published"]);
  // the log follows new lines, unless someone has scrolled up to read
  let logEl: HTMLDivElement | undefined = $state();
  let stick = true;
  $effect(() => {
    logged.length;
    if (logEl && stick) queueMicrotask(() => logEl && (logEl.scrollTop = logEl.scrollHeight));
  });
  const onLogScroll = () => { if (logEl) stick = logEl.scrollHeight - logEl.scrollTop - logEl.clientHeight < 40; };
  const logged = $derived(events.filter((e) => LOGGED.has(e.type) &&
    !(e.type === "initiative.changed" && !e.payload.turn) &&
    !(e.type === "scene.changed" && (e.payload.unchanged_for ?? []).includes(myId))));     // review S12
  let today = $state<{ label: string; weekday: string; time?: string } | null>(null);
  let weather = $state<string | null>(null);
  let weatherTable = $state<string | null>(null);
  async function loadDate() {
    try {
      const c = await api("GET", `/api/campaigns/${id}/calendar`);
      today = c.today; weather = c.weather ?? null; weatherTable = c.weather_table ?? null;
    } catch { today = null; }
  }
  async function advance(days: number) {
    today = (await api("POST", `/api/campaigns/${id}/calendar/advance`, { days })).today;
  }
  let lastRoll = $state("");
  let myId = $state(0);
  let inviteUrl = $state("");

  const names = $derived(new Map(members.map((m) => [m.user_id, m.username])));
  const isGm = $derived(role === "dm" || role === "codm");

  // someone who joined after the page loaded: fetch the member list again, at most every few seconds
  let membersPending = false;
  function refreshMembers() {
    if (membersPending) return;
    membersPending = true;
    setTimeout(async () => { try { await load(id); } finally { membersPending = false; } }, 500);
  }

  async function load(cid: number) {
    const c = await api("GET", `/api/campaigns/${cid}`);
    title = c.title;
    role = c.role;
    members = c.members;
  }

  // One socket per campaign id: switching campaigns closes the old one and opens a fresh one.
  let table: Table | null = null;
  $effect(() => {
    const cid = id;
    events = [];
    load(cid);
    loadDate();
    const t = new Table(cid, token() ?? "", (e, live) => {
                          if (live && e.type === "handout.shown" && e.actor !== myId) showHandout(e.payload.path, e.payload.title);
                          events = events.length && e.seq < events[events.length - 1].seq
                            ? [...events, e].sort((a, b) => a.seq - b.seq) : [...events, e];
                          if (e.actor && !names.has(e.actor)) refreshMembers();
                          if (e.type.startsWith("codex.")) codexChanges += 1;
                          if (e.type === "time.advanced" || e.type === "weather.changed") loadDate();
                          if (e.type.startsWith("session.") || e.type.startsWith("recap.") || e.type === "plan.ticked") sessionChanges += 1;
                          if (/^(session|recap|rest|loot|xp|level|time|weather|codex|handout|rolltable)\./.test(e.type) ||
                              e.type === "chat" || e.type === "roll" || e.type === "note") recordChanges += 1;
                          if (/^(rest|loot|xp|level)\./.test(e.type)) partyChanges += 1;
                          if (e.type === "audio.changed") audioChanges += 1;
                          if (e.type === "map.render") mapChanges += 1;
                          if (/^(scene|token|drawing|table|initiative|fog|walls|door|template|save)/.test(e.type)) tableChanges += 1;
                        },
                        (s, detail) => {
                          status = s;
                          if (s === "open" && detail) { role = detail; myId = t.userId; tableChanges += 1; }
                          if (s === "closed" && detail) { error = detail; ended = true; }
                        });
    t.onTransient = (m) => { if (m.type === "point") lastPoint = { ...m, at: performance.now() }; };
    t.start();
    table = t;
    return () => t.stop();
  });

  async function sendChat(e: SubmitEvent) {
    e.preventDefault();
    if (!text.trim()) return;
    error = "";
    try { await table!.send({ type: "chat", text, to: toGm ? "gm" : "all" }); text = ""; }
    catch (err) { error = String(err); }
  }

  // advantage or disadvantage for the next d20 roll, from anywhere; back to normal after one (P6-D3)
  let rollMode = $state<"" | "adv" | "dis">("");
  function modeFor(x: string, kind?: CardKind): { mode?: "adv" | "dis" } {
    if (!rollMode || !takesMode(x, kind)) return {};
    const m = rollMode;
    rollMode = "";
    return { mode: m };
  }

  async function sendRoll(e?: SubmitEvent) {
    e?.preventDefault();
    error = "";
    const m = modeFor(expr);
    try { await table!.send({ type: "roll", expr, label, secret, ...m }); }
    catch (err) { error = String(err); if (m.mode) rollMode = m.mode; }
  }

  async function quick(x: string) { expr = x; await sendRoll(); }

  // Rolls from stat blocks and cards go to the table; GMs roll them in secret unless they untick it.
  // Damage cards aimed at a token can be applied from the log (T3.11): GMs to anything, a player to their PC
  let ownPcs = $state<number[]>([]);
  let mult = $state<Record<number, string>>({});
  // keyed by the card's id, shared by every audience's copy of the roll (review C1); players get no amount
  const applied = $derived(new Map(events.filter((e) => e.type === "damage.applied").map((e) => [e.payload.card_id, e.payload])));
  async function applyCard(seq: number, tid: number) {
    error = "";
    const m = mult[seq];
    try { await api("POST", `/api/campaigns/${id}/tokens/${tid}/damage`, { card: seq, ...(m ? { multiplier: Number(m) } : {}) }); }
    catch (err) { error = (err as Error).message; }
  }

  async function rollFrom(e: string, l: string, kind?: CardKind, target?: string | number, extra?: object): Promise<boolean> {
    error = "";
    const card = kind ? { card: { kind, ...(target !== undefined && target !== "" ? { target } : {}), ...(extra ?? {}) } } : {};
    const m = modeFor(e, kind);
    try { await table!.send({ type: "roll", expr: e, label: l, secret: isGm && secret, ...card, ...m });
          lastRoll = l; return true; }
    catch (err) { error = String(err); if (m.mode) rollMode = m.mode; return false; }
  }

  // a handout the DM shows to the table opens for everyone (T2.13)
  let handout = $state<{ title: string; url: string } | null>(null);
  let handoutSeq = 0;
  async function showHandout(path: string, title: string) {
    const mine = ++handoutSeq;                  // only the newest handout opens (review F9)
    try {
      const res = await fetch(`/api/campaigns/${id}/codex-image/${path.split("/").map(encodeURIComponent).join("/")}`,
                              { headers: { Authorization: `Bearer ${token() ?? ""}` } });
      if (!res.ok || mine !== handoutSeq) return;
      const blob = await res.blob();
      if (mine !== handoutSeq) return;
      if (handout) URL.revokeObjectURL(handout.url);
      handout = { title, url: URL.createObjectURL(blob) };
    } catch { /* a handout that fails to load just doesn't open */ }
  }
  function closeHandout() { if (handout) URL.revokeObjectURL(handout.url); handout = null; }

  async function makeInvite() {
    const r = await api("POST", `/api/campaigns/${id}/invites`, { role: inviteRole });
    inviteUrl = r.url.startsWith("/") ? `${location.origin}${r.url}` : r.url;
  }

  // the damage under an attack card, rolled once, at the attack's target, doubled on a natural 20 (P6-D4)
  let damaged = $state(new Set<string>());
  async function rollDamage(e: TableEvent) {
    const c = e.payload.card;
    damaged = new Set([...damaged, c.id]);
    const base = String(e.payload.label ?? "").replace(/ attack$/, "");
    let sent = 0;
    for (const d of c.damage as AttackDamage[])
      if (await rollFrom(d.expr, `${base} damage${c.crit ? " (critical)" : ""}`, "damage", c.target_id,
                     { ...(d.type ? { type: d.type } : {}), ...(d.magical ? { magical: true } : {}), ...(c.crit ? { crit: true } : {}) }))
        sent += 1;
    if (!sent) damaged = new Set([...damaged].filter((x) => x !== c.id));   // nothing went out: offer it again (F6)
  }
  // a lost connection after it was open shows a banner until it's back (T6.3)
  let wasOpen = $state(false);
  let ended = $state(false);                    // closed for good (removed, logged out): no banner, the error says why
  $effect(() => { if (status === "open") wasOpen = true; });

  const who = (e: TableEvent) => (e.actor ? names.get(e.actor) ?? `user ${e.actor}` : "server");
</script>

{#if handout}
  <div class="modal" role="dialog" aria-label={handout.title} data-testid="handout-modal">
    <div class="panel stack">
      <div class="row"><h3>{handout.title}</h3><button class="ghost" onclick={closeHandout} data-testid="handout-close">Close</button></div>
      <img src={handout.url} alt={handout.title} />
    </div>
  </div>
{/if}
{#if wasOpen && status !== "open" && !ended}
  <div class="banner" role="status" data-testid="conn-lost">The connection to the table was lost. Reconnecting…</div>
{/if}
<div class="row tabs">
  <h2>{title}</h2><span class="muted">{role}</span>
  {#if today}<span class="date" data-testid="today">{today.weekday}, {today.label}</span>
    <span class="date" data-testid="clock">{today.time}</span>{/if}
  {#if weather}<span class="date" data-testid="weather">{weather}</span>{/if}
  {#if today && isGm}<button class="ghost small" onclick={() => advance(1)} data-testid="day-plus">+1 day</button>{/if}
  <button class:ghost={tab !== "table"} onclick={() => (tab = "table")} data-testid="tab-table">Table</button>
  <button class:ghost={tab !== "sessions"} onclick={() => (tab = "sessions")} data-testid="tab-sessions">Sessions</button>
  <button class:ghost={tab !== "characters"} onclick={() => (tab = "characters")} data-testid="tab-characters">Characters</button>
  {#if isGm}<button class:ghost={tab !== "party"} onclick={() => (tab = "party")} data-testid="tab-party">Party</button>{/if}
  <button class:ghost={tab !== "codex"} onclick={() => (tab = "codex")} data-testid="tab-codex">Codex</button>
  {#if isGm}<button class:ghost={tab !== "encounters"} onclick={() => (tab = "encounters")} data-testid="tab-encounters">Encounters</button>{/if}
  <button class:ghost={tab !== "compendium"} onclick={() => (tab = "compendium")} data-testid="tab-compendium">Compendium</button>
  {#if role !== "spectator"}
    <span class="modes" role="group" aria-label="Next d20 roll">
      {#each [["", "Normal"], ["adv", "Advantage"], ["dis", "Disadvantage"]] as [m, l]}
        <button class="small" class:ghost={rollMode !== m} aria-pressed={rollMode === m} onclick={() => (rollMode = m as any)}
                data-testid={`roll-mode-${m || "normal"}`}>{l}</button>
      {/each}
    </span>
  {/if}
  {#if lastRoll && tab !== "table"}<span class="muted" data-testid="last-roll">rolled: {lastRoll}</span>{/if}
  <span class="status" data-testid="status">{status}</span>
</div>
{#if tab === "compendium"}
  <Compendium campaign={id} roll={rollFrom} />
{:else if tab === "encounters"}
  <Encounters campaign={id} />
{:else if tab === "sessions"}
  <Sessions campaign={id} {isGm} changes={sessionChanges} record={recordChanges} />
{:else if tab === "codex"}
  <Codex campaign={id} {isGm} changes={codexChanges} />
{:else if tab === "characters"}
  <Characters campaign={id} me={myId} {isGm} roll={rollFrom} />
{:else if tab === "party"}
  <Party campaign={id} changes={partyChanges} />
{/if}
<div class:hidden={tab !== "table"}>
  <MapView campaign={id} {isGm} {members} changes={tableChanges} {mapChanges} me={myId} send={sendTable} point={lastPoint} roll={rollFrom}
           bind:ownPcs />
</div>
<div class="layout" class:hidden={tab !== "table"}>
  <section class="stack log-col">
    <div class="panel log" data-testid="log" bind:this={logEl} onscroll={onLogScroll}>
      {#each logged as e (e.seq)}
        <div class="line" class:private={e.audience !== "all"} data-testid="log-line">
          <span class="who">{who(e)}</span>
          {#if e.type === "chat"}
            <span>{e.payload.text}</span>{#if e.payload.to === "gm"}<span class="tag">to GM</span>{/if}
          {:else if e.type === "codex.revealed"}
            <span class="muted">revealed {e.payload.secret ? "a secret in" : ""} “{e.payload.title}” in the codex</span>
          {:else if e.type === "scene.changed"}
            <span class="muted">{e.payload.scene ? "the table moves to a new scene" : "the map is cleared"}</span>
          {:else if e.type === "time.advanced"}
            <span class="muted">time passes: it is now {e.payload.weekday}, {e.payload.label}{e.payload.time ? `, ${e.payload.time}` : ""}</span>
          {:else if e.type === "weather.changed"}
            <span class="muted" data-testid="log-weather">{e.payload.text ? `the weather: ${e.payload.text}` : "the weather is cleared"}</span>
          {:else if e.type === "rolltable.rolled"}
            <span class="card" data-testid="log-table"><span class="kind">table</span>{e.payload.table}{e.payload.roll !== null && e.payload.roll !== undefined ? ` (${e.payload.roll})` : ""}:
              <strong>{e.payload.text}</strong></span>
            {#if e.audience !== "all"}<span class="tag">secret</span>{/if}
          {:else if e.type === "session.started" || e.type === "session.ended"}
            <span class="turn" data-testid="log-session">session {e.payload.number}, “{e.payload.title}”, {e.type === "session.started" ? "begins" : "ends"}</span>
          {:else if e.type === "rest.taken"}
            <span class="turn" data-testid="log-rest">{e.payload.kind} rest: {e.payload.chars.map((c: any) => c.name + (c.benefit ? "" : " (no benefit)")).join(", ")}</span>
          {:else if e.type === "rest.hit_die"}
            <span class="muted" data-testid="log-hitdie">{e.payload.name} spends a {e.payload.die}: {e.payload.roll} {e.payload.con >= 0 ? "+" : "−"} {Math.abs(e.payload.con)}, +{e.payload.healed} HP</span>
          {:else if e.type === "rest.finished"}
            <span class="muted">the short rest ends</span>
          {:else if e.type === "loot.awarded"}
            <span class="card" data-testid="log-loot"><span class="kind">loot</span>{e.payload.shares.map((sh: any) =>
              `${sh.name}: ${[...Object.entries(sh.coins).map(([k, v]) => `${v} ${k}`), ...sh.items.map((i: any) => i.qty > 1 ? `${i.qty} × ${i.name}` : i.name)].join(", ")}`).join("; ")}</span>
          {:else if e.type === "xp.awarded"}
            <span class="card" data-testid="log-xp"><span class="kind">XP</span>{e.payload.each} each{e.payload.encounter ? ` for ${e.payload.encounter}` : ""}
              to {e.payload.chars.map((c: any) => c.name + (c.ready ? " (level ready)" : "")).join(", ")}</span>
          {:else if e.type === "level.granted"}
            <span class="turn" data-testid="log-level">a new level for {e.payload.chars.map((c: any) => c.name).join(", ")}</span>
          {:else if e.type === "recap.published"}
            <span class="turn" data-testid="log-recap">the recap of session {e.payload.number} is published</span>
          {:else if e.type === "note"}
            <span class="muted" data-testid="log-note">{e.payload.text}</span>
          {:else if e.type === "initiative.changed"}
            <span class="turn" data-testid="log-turn">round {e.payload.round}: {e.payload.turn}'s turn</span>
          {:else if e.type === "roll" && e.payload.card}
            {@const c = e.payload.card}
            <span class="card" class:crit={c.crit} class:fumble={c.fumble} data-testid="roll-card">
              <span class="kind">{c.kind}</span>
              {e.payload.label ? `${e.payload.label}` : ""}{c.target ? ` vs ${c.target}` : ""}:
              <strong>{e.payload.total}</strong>
              {#if c.crit}<span class="tag hit">natural 20</span>{:else if c.fumble}<span class="tag">natural 1</span>{/if}
              {#if c.hit !== undefined}<span class="tag" class:hit={c.hit} data-testid="card-verdict">{c.hit ? "hit" : "miss"}</span>{/if}
              {#if c.ac !== undefined}<span class="muted small-text" data-testid="card-ac">AC {c.ac}</span>{/if}
              {#if c.kind === "attack" && c.damage && c.hit !== false && (isGm || e.actor === myId)}
                {#if damaged.has(c.id)}<span class="tag" data-testid="card-damage-rolled">damage rolled</span>
                {:else}<button class="small" onclick={() => rollDamage(e)} data-testid="card-damage">{c.crit ? "Critical damage" : "Damage"}</button>{/if}
              {/if}
              {#if c.type}<span class="muted small-text">{c.type}{c.magical ? " (magical)" : ""}</span>{/if}
              {#if c.result}<span class="tag" data-testid="card-result">{c.result}</span>{/if}
              <span class="muted">{e.payload.text}</span>
              {#if c.kind === "damage" && c.target_id}
                {#if applied.has(c.id)}
                  <span class="tag" data-testid="card-applied">applied{applied.get(c.id)?.amount !== undefined ? ` ${applied.get(c.id)?.amount}` : ""}</span>
                {:else if isGm || ownPcs.includes(c.target_id)}
                  {#if isGm}<select class="small" bind:value={mult[e.seq]} title="multiplier" data-testid="card-mult">
                    <option value="">auto</option><option value="0">×0</option><option value="0.5">×½</option>
                    <option value="1">×1</option><option value="2">×2</option></select>{/if}
                  <button class="small" onclick={() => applyCard(e.seq, c.target_id)} data-testid="card-apply">Apply</button>
                {/if}
              {/if}</span>
          {:else if e.type === "roll"}
            <span class="roll">{e.payload.label ? `${e.payload.label}: ` : ""}<strong>{e.payload.total}</strong>
              <span class="muted">{e.payload.text}</span></span>
            {#if e.payload.secret}<span class="tag">secret</span>{/if}
          {/if}
        </div>
      {/each}
    </div>
    <form class="row" onsubmit={sendChat}>
      <input class="grow" placeholder="Say something" bind:value={text} data-testid="chat-input" />
      <label class="row"><input type="checkbox" bind:checked={toGm} /> to GM</label>
      <button data-testid="chat-send">Send</button>
    </form>
    {#if role !== "spectator"}
      <form class="row" onsubmit={sendRoll}>
        <input placeholder="Dice, e.g. d20adv+5" bind:value={expr} data-testid="dice-input" />
        <input placeholder="Label" bind:value={label} />
        <label class="row"><input type="checkbox" bind:checked={secret} /> secret</label>
        <button data-testid="dice-roll">Roll</button>
      </form>
      <div class="row">
        {#each ["d20", "d20adv", "d20dis", "d4", "d6", "d8", "d10", "d12", "d100"] as d}
          <button class="ghost" onclick={() => quick(d)}>{d}</button>
        {/each}
      </div>
    {/if}
    {#if error}<p class="error">{error}</p>{/if}
  </section>

  <aside class="stack">
    <RestPrompt campaign={id} changes={partyChanges} />
    <AudioPlayer campaign={id} {isGm} changes={audioChanges} />
    {#if isGm}<AudioPanel campaign={id} changes={audioChanges} />{/if}
    <DmScreen campaign={id} {isGm} {today} {weather} {weatherTable} />
    <div class="panel stack">
      <h3>Table</h3>
      {#each members as m (m.user_id)}<div class="row"><span>{m.username}</span><span class="muted">{m.role}</span></div>{/each}
    </div>
    {#if isGm}
      <div class="panel stack">
        <h3>Invite</h3>
        <div class="row">
          <select bind:value={inviteRole} data-testid="invite-role">
            <option value="player">player</option><option value="spectator">spectator</option>
            {#if role === "dm"}<option value="codm">co-DM</option>{/if}
          </select>
          <button onclick={makeInvite} data-testid="invite-make">Make link</button>
        </div>
        {#if inviteUrl}<input readonly value={inviteUrl} data-testid="invite-url" />{/if}
      </div>
    {/if}
  </aside>
</div>

<style>
  .banner { position: sticky; top: 0; z-index: 5; background: #6b2a1a; color: #fff; padding: 0.4rem 0.8rem;
            border-radius: 6px; margin-bottom: 0.5rem; }
  .modes { display: inline-flex; gap: 0.2rem; }

  .layout { display: grid; grid-template-columns: 1fr 280px; gap: 1rem; }
  @media (max-width: 760px) { .layout { grid-template-columns: 1fr; } }
  .log { height: 30vh; overflow-y: auto; display: flex; flex-direction: column; gap: 0.35rem; }
  .line { display: flex; gap: 0.5rem; align-items: baseline; flex-wrap: wrap; }
  .line.private { color: var(--gm); }
  .who { font-weight: 600; min-width: 6rem; }
  .tag { font-size: 0.75rem; border: 1px solid var(--line); border-radius: 4px; padding: 0 0.3rem; }
  .grow { flex: 1; min-width: 10rem; }
  .status { margin-left: auto; font-size: 0.8rem; color: var(--muted); }
  .tabs { margin-bottom: 0.75rem; }
  .date { font-size: 0.85rem; color: var(--accent); }
  .small { font-size: 0.8rem; padding: 0.15rem 0.5rem; }
  .hidden { display: none; }
  .modal { position: fixed; inset: 0; background: rgba(0, 0, 0, 0.7); display: grid; place-items: center; z-index: 10; }
  .modal .panel { max-width: 90vw; max-height: 90vh; overflow: auto; }
  .modal img { max-width: 85vw; max-height: 75vh; }
  .card { border-left: 3px solid var(--accent); padding-left: 0.4rem; }
  .card.crit { border-color: #3b3; }
  .card.fumble { border-color: #d33; }
  .kind { font-size: 0.7rem; text-transform: uppercase; letter-spacing: 0.05em; color: var(--muted); margin-right: 0.3rem; }
  .hit { border-color: #3b3; color: #3b3; }
  .turn { color: var(--accent); font-weight: 600; }
</style>
