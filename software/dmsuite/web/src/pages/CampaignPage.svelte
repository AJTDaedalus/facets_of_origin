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
                          if (live && e.type === "roll" && e.actor === myId && myId &&
                              !(isGm && e.payload.card?.kind === "initiative")) toastRoll(e);   // review L1
                          if (live && tab !== "table" && e.actor !== myId && (e.type === "chat" || e.type === "roll")) unread += 1;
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

  // the log names a player's character when they have exactly one (T6.10); the account name goes beside it
  let chars = $state<{ id: number; name: string; owner: number }[]>([]);
  async function loadChars() { try { chars = await api("GET", `/api/campaigns/${id}/characters`); } catch { /* keep the old list */ } }
  $effect(() => { id; if (tab === "table") loadChars(); });
  const charName = $derived.by(() => {
    const gms = new Set(members.filter((m) => m.role === "dm" || m.role === "codm").map((m) => m.user_id));
    const by = new Map<number, string[]>();
    for (const c of chars) if (!gms.has(c.owner)) by.set(c.owner, [...(by.get(c.owner) ?? []), c.name]);   // review L2
    return new Map([...by].filter(([, n]) => n.length === 1).map(([u, n]) => [u, n[0]]));
  });
  const who = (e: TableEvent) => (e.actor ? charName.get(e.actor) ?? names.get(e.actor) ?? `user ${e.actor}` : "server");
  const account = (e: TableEvent) => {
    const u = e.actor ? names.get(e.actor) ?? "" : "";
    return e.actor && charName.has(e.actor) && u.toLowerCase() !== charName.get(e.actor)!.toLowerCase() ? u : "";
  };

  // the rules, tables, names, weather, audio and invites sit in a drawer opened from the header (T6.10)
  let screenOpen = $state(false);

  // a toast for each of your own rolls, on whatever tab you're on (T6.11); the log stays the record
  type Toast = { n: number; label: string; total: number; text: string; nat: number | null; secret: boolean };
  let toasts = $state<Toast[]>([]);
  let toastCount = 0;
  function natural(p: Record<string, any>): number | null {
    if (typeof p.card?.nat === "number") return p.card.nat;
    const m = /^1d20 \[(\d+)\]/.exec(String(p.text ?? ""));        // a plain d20 roll with one die
    return m && !/d20.*d20/.test(String(p.text)) ? Number(m[1]) : null;
  }
  function toastRoll(e: TableEvent) {
    const p = e.payload;
    const t: Toast = { n: ++toastCount, label: String(p.label || p.expr || "Roll"), total: p.total, text: String(p.text ?? ""),
                       nat: natural(p), secret: !!p.secret };
    toasts = [...toasts.slice(-2), t];
    const h = setTimeout(() => { timers.delete(h); toasts = toasts.filter((x) => x.n !== t.n); }, 8000);
    timers.add(h);
  }
  const timers = new Set<ReturnType<typeof setTimeout>>();
  $effect(() => () => { for (const h of timers) clearTimeout(h); timers.clear(); });      // review L4

  // chat and others' rolls that arrive while you're on another tab mark the Table tab (review L15)
  let unread = $state(0);
  $effect(() => {
    if (tab !== "table") return;
    unread = 0;
    stick = true;                                       // back on the table, the log shows its newest lines (L13)
    queueMicrotask(() => logEl && (logEl.scrollTop = logEl.scrollHeight));
  });

  // your turn: a banner on every tab and the page title, until the turn passes (T6.11)
  let myTurn = $state<{ entry: string; name: string } | null>(null);
  const baseTitle = document.title;
  $effect(() => {
    document.title = myTurn ? `Your turn: ${myTurn.name} · ${baseTitle}` : baseTitle;
    return () => { document.title = baseTitle; };
  });
  async function endTurn() {
    if (!myTurn) return;
    error = "";
    try { await api("POST", `/api/campaigns/${id}/initiative/next`, { from: myTurn.entry }); tableChanges += 1; }
    catch (err) { error = (err as Error).message; }
  }
</script>

<svelte:window onkeydown={(k) => { if (k.key === "Escape" && screenOpen) screenOpen = false; }} />

{#if handout}
  <div class="modal" role="dialog" aria-label={handout.title} data-testid="handout-modal">
    <div class="panel stack">
      <div class="row"><h3>{handout.title}</h3><button class="ghost" onclick={closeHandout} data-testid="handout-close">Close</button></div>
      <img src={handout.url} alt={handout.title} />
    </div>
  </div>
{/if}

{#snippet rail()}
  <RestPrompt campaign={id} changes={partyChanges} />
  <section class="talkbox panel" aria-label="Log, chat and dice">
  <div class="panel log" data-testid="log" bind:this={logEl} onscroll={onLogScroll}>
    {#each logged as e (e.seq)}
      <div class="line" class:private={e.audience === "gm" || e.audience.startsWith("gm+")} data-testid="log-line">
        <span class="who" data-testid="log-who">{who(e)}{#if account(e)}<span class="acct">{account(e)}</span>{/if}</span>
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
          {#if e.audience === "gm" || e.audience.startsWith("gm+")}<span class="tag">secret</span>{/if}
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
            {#if c.crit}<span class="tag hit">natural 20</span>{:else if c.fumble}<span class="tag bad">natural 1</span>{/if}
            {#if c.hit !== undefined}<span class="tag" class:hit={c.hit} class:bad={c.hit === false} data-testid="card-verdict">{c.hit ? "hit" : "miss"}</span>{/if}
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
                {#if isGm}<select class="small" bind:value={mult[e.seq]} title="multiplier" aria-label="Damage multiplier" data-testid="card-mult">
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
  <form class="row talk" onsubmit={sendChat}>
    <input class="grow" placeholder="Say something" aria-label="Chat message" bind:value={text} data-testid="chat-input" />
    <label class="row check"><input type="checkbox" bind:checked={toGm} /> to GM</label>
    <button data-testid="chat-send">Send</button>
  </form>
  {#if role !== "spectator"}
    <form class="row dice" onsubmit={sendRoll}>
      <input class="expr" placeholder="d20adv+5" aria-label="Dice to roll" bind:value={expr} data-testid="dice-input" />
      <input class="grow" placeholder="Label" aria-label="Roll label" bind:value={label} data-testid="dice-label" />
      <label class="row check"><input type="checkbox" bind:checked={secret} /> secret</label>
      <button class="primary" data-testid="dice-roll">Roll</button>
    </form>
    <div class="row quick" role="group" aria-label="Quick rolls">
      {#each ["d20", "d20adv", "d20dis", "d4", "d6", "d8", "d10", "d12", "d100"] as d}
        <button class="small" onclick={() => quick(d)}>{d}</button>
      {/each}
    </div>
  {/if}
    {#if error}<p class="error">{error}</p>{/if}
  </section>
  <AudioPlayer campaign={id} {isGm} changes={audioChanges} />
{/snippet}

<div class="campaign" class:on-table={tab === "table"} class:with-screen={screenOpen}>
  {#if wasOpen && status !== "open" && !ended}
    <div class="banner" role="status" data-testid="conn-lost">The connection to the table was lost. Reconnecting…</div>
  {/if}
  {#if myTurn}
    <div class="turn-banner" role="status" data-testid="turn-banner">
      <span class="serif"><b>{myTurn.name}</b>, it's your turn.</span>
      <button class="primary small" onclick={endTurn} data-testid="turn-end">End my turn</button>
    </div>
  {/if}
  <div class="head">
    <div class="row top">
      <h2 class="serif">{title}</h2><span class="chip">{role}</span>
      {#if today}<span class="date"><span data-testid="today">{today.weekday}, {today.label}</span>
        <span class="tabular" data-testid="clock">{today.time}</span></span>{/if}
      {#if weather}<span class="date" data-testid="weather">{weather}</span>{/if}
      {#if today && isGm}<button class="small" onclick={() => advance(1)} data-testid="day-plus">+1 day</button>{/if}
      <span class="spacer"></span>
      {#if role !== "spectator"}
        <span class="seg modes" role="group" aria-label="Next d20 roll">
          {#each [["", "Normal"], ["adv", "Advantage"], ["dis", "Disadvantage"]] as [m, l]}
            <button class="small toggle" aria-pressed={rollMode === m} onclick={() => (rollMode = m as any)}
                    data-testid={`roll-mode-${m || "normal"}`}>{l}</button>
          {/each}
        </span>
      {/if}
      <button class="small toggle" aria-pressed={screenOpen} aria-expanded={screenOpen} aria-controls="dm-screen-drawer"
              onclick={() => (screenOpen = !screenOpen)} data-testid="screen-open">Screen</button>
      <span class="status" class:ok={status === "open"} data-testid="status">{status}</span>
    </div>
    <div role="tablist" aria-label="Campaign" class="tabs">
      {#each [["table", "Table"], ["sessions", "Sessions"], ["characters", "Characters"], ...(isGm ? [["party", "Party"]] : []),
               ["codex", "Codex"], ...(isGm ? [["encounters", "Encounters"]] : []), ["compendium", "Compendium"]] as [k, l] (k)}
        <button role="tab" aria-selected={tab === k} onclick={() => (tab = k as any)} data-testid={`tab-${k}`}>{l}{#if k === "table" && unread}<span class="chip unread" aria-label={`${unread} new`} data-testid="unread">{unread}</span>{/if}</button>
      {/each}
    </div>
  </div>

  <div class="body">
    <div class="content">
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
      <div class="tableview" class:hidden={tab !== "table"}>
        <MapView campaign={id} {isGm} {members} changes={tableChanges} {mapChanges} me={myId} send={sendTable} point={lastPoint} roll={rollFrom}
                 bind:ownPcs bind:myTurn {rail} />
      </div>
    </div>

    <aside class="drawer stack" id="dm-screen-drawer" class:hidden={!screenOpen} aria-label="Screen" data-testid="screen-drawer">
      <div class="row"><h3 class="serif">Screen</h3><span class="spacer"></span>
        <button class="quiet small" onclick={() => (screenOpen = false)} aria-label="Close the screen">Close</button></div>
      {#if isGm}<AudioPanel campaign={id} changes={audioChanges} />{/if}
      <DmScreen campaign={id} {isGm} {today} {weather} {weatherTable} />
      <div class="panel stack">
        <h3>At the table</h3>
        {#each members as m (m.user_id)}<div class="row"><span>{m.username}</span>{#if charName.get(m.user_id)}<span class="muted">{charName.get(m.user_id)}</span>{/if}<span class="chip">{m.role}</span></div>{/each}
      </div>
      {#if isGm}
        <div class="panel stack">
          <h3>Invite</h3>
          <div class="row">
            <select bind:value={inviteRole} aria-label="Invite as" data-testid="invite-role">
              <option value="player">player</option><option value="spectator">spectator</option>
              {#if role === "dm"}<option value="codm">co-DM</option>{/if}
            </select>
            <button class="primary" onclick={makeInvite} data-testid="invite-make">Make link</button>
          </div>
          {#if inviteUrl}<input readonly value={inviteUrl} aria-label="Invite link" data-testid="invite-url" />{/if}
        </div>
      {/if}
    </aside>
  </div>
</div>

<div class="toasts" class:beside-rail={tab === "table"} data-testid="roll-toasts" aria-live="polite" role="status">
  {#each toasts as t (t.n)}
    <div class="toast parchment" class:crit={t.nat === 20} class:fumble={t.nat === 1} data-testid="roll-toast" data-n={t.n}>
      <div class="t-head"><span class="t-label">{t.label}</span>{#if t.secret}<span class="chip gm">secret</span>{/if}</div>
      <div class="t-main"><span class="t-total serif" data-testid="roll-toast-total">{t.total}</span>
        {#if t.nat === 20}<span class="t-nat">a natural 20!</span>{:else if t.nat === 1}<span class="t-nat">a natural 1</span>{/if}</div>
      <div class="t-text tabular">{t.text}</div>
    </div>
  {/each}
</div>
{#if lastRoll}<span class="visually-hidden" data-testid="last-roll">Your last roll: {lastRoll}</span>{/if}

<style>
  .campaign { display: flex; flex-direction: column; gap: var(--s2); }
  .banner { position: sticky; top: 0; z-index: 6; background: var(--raised); color: var(--text); border: 1px solid var(--blood); padding: 0.4rem 0.8rem;
            border-radius: var(--r-control); }
  .turn-banner { position: sticky; top: 0; z-index: 5; display: flex; align-items: center; gap: var(--s3);
                 padding: var(--s2) var(--s4); border-radius: var(--r-control); font-size: var(--fs-md);
                 background: linear-gradient(90deg, var(--ember), var(--surface)); border: 1px solid var(--brass);
                 box-shadow: var(--shadow-float); }
  .turn-banner b { color: var(--brass); }

  .head { display: flex; flex-direction: column; gap: 0; border-bottom: 1px solid var(--hairline); }
  .top { gap: var(--s2) var(--s3); }
  h2 { margin: 0; font-size: var(--fs-lg); font-weight: 600; letter-spacing: 0.01em; }
  .spacer { flex: 1; }
  .date { font-size: var(--fs-sm); color: var(--brass); }
  .status { font-size: var(--fs-cap); color: var(--muted); }
  .status::before { content: "●"; margin-right: 0.3em; color: var(--blood); }
  .status.ok::before { color: var(--verdigris); }
  .tabs { margin-top: var(--s1); }

  .body { display: grid; grid-template-columns: minmax(0, 1fr); gap: var(--s4); }
  .with-screen .body { grid-template-columns: minmax(0, 1fr) 340px; }
  .content { min-width: 0; }
  .drawer { min-width: 0; }
  .drawer h3 { margin: 0; }
  .hidden { display: none !important; }

  /* the Table tab takes the screen: the map and its rails fill the height under the header (T6.10) */
  .on-table { height: 100%; min-height: 0; }
  .on-table .body { flex: 1; min-height: 0; }
  .on-table .content { min-height: 0; display: flex; flex-direction: column; }
  .on-table .tableview { flex: 1; min-height: 0; }
  .on-table .drawer { overflow-y: auto; min-height: 0; padding-right: var(--s1); }

  .talkbox { display: flex; flex-direction: column; gap: var(--s2); padding: var(--s3); min-height: 0; flex: 1; }
  .log { flex: 1; min-height: 8rem; overflow-y: auto; display: flex; flex-direction: column; gap: 0.3rem;
         font-size: var(--fs-sm); background: var(--ink); border: 1px solid var(--hairline); border-radius: var(--r-control);
         padding: var(--s2); }
  .line { line-height: 1.45; }
  .line > :global(*) { margin-right: 0.3rem; }
  .line.private { color: var(--arcane); }
  .line.private::before { content: "GM"; font-size: 0.65rem; border: 1px solid var(--arcane); border-radius: 3px; padding: 0 0.2rem;
                          margin-right: 0.3rem; }
  .who { font-weight: 600; color: var(--text); }
  .acct { font-weight: 400; color: var(--muted); font-size: var(--fs-cap); margin-left: 0.3rem; }
  .talk .grow, .dice .grow { min-width: 5rem; }
  .dice .expr { width: 7.5rem; }
  .check { gap: 0.25rem; font-size: var(--fs-sm); }
  .quick { gap: var(--s1); }
  .quick button { padding: 0.1rem 0.45rem; }
  .card { border-left: 3px solid var(--brass); padding-left: 0.4rem; }
  .card.crit { border-color: var(--verdigris); }
  .card.fumble { border-color: var(--blood); }
  .kind { font-size: var(--fs-cap); text-transform: uppercase; letter-spacing: 0.05em; color: var(--muted); margin-right: 0.3rem; }
  .turn { color: var(--brass); font-weight: 600; }

  .modal { position: fixed; inset: 0; background: rgba(0, 0, 0, 0.7); display: grid; place-items: center; z-index: 10; }
  .modal .panel { max-width: 90vw; max-height: 90vh; overflow: auto; }
  .modal img { max-width: 85vw; max-height: 75vh; }

  /* the roll toast: parchment, the total large in the serif, gone after a few seconds */
  .toasts { position: fixed; top: 6.5rem; right: var(--s5); z-index: 20; display: flex; flex-direction: column;
            gap: var(--s2); pointer-events: none; width: 17rem; }
  .toasts.beside-rail { top: 11rem; right: calc(340px + var(--s5)); }
  .toast { border-radius: var(--r-panel); padding: var(--s2) var(--s3); box-shadow: var(--shadow-float);
           border-left: 5px solid var(--brass); animation: toast-in 0.18s ease-out; }
  .toast.crit { border-left-color: var(--verdigris); box-shadow: var(--shadow-float), 0 0 18px rgba(255, 212, 121, 0.6); }
  .toast.fumble { border-left-color: var(--rubric); }
  .t-head { display: flex; gap: var(--s2); align-items: center; font-size: var(--fs-sm); font-weight: 600; color: var(--rubric); }
  .t-label { overflow-wrap: anywhere; }
  .t-main { display: flex; align-items: baseline; gap: var(--s2); }
  .t-total { font-size: var(--fs-xxl); font-weight: 700; line-height: 1.1; }
  .t-nat { font-family: var(--serif); font-style: italic; font-weight: 600; color: var(--rubric); }
  .t-text { font-size: var(--fs-sm); color: var(--parch-muted); overflow-wrap: anywhere; }
  @keyframes toast-in { from { opacity: 0; transform: translateY(-6px); } to { opacity: 1; transform: none; } }

  @media (max-width: 900px) {
    .with-screen .body { grid-template-columns: minmax(0, 1fr); }
    .with-screen .drawer { order: -1; }
  }
  @media (max-width: 760px) {
    .on-table { height: auto; }
    .toasts, .toasts.beside-rail { top: auto; bottom: var(--s3); left: var(--s2); right: var(--s2); width: auto; }
    .t-total { font-size: var(--fs-xl); }
  }
</style>
