<script lang="ts">
  import { api, token } from "../lib/api";
  import { Table, type TableEvent } from "../lib/table";
  import { signed, takesMode, type AttackDamage, type CardExtra, type CardKind } from "../lib/fmt";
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
  import Macros from "../components/Macros.svelte";
  import { ask } from "../lib/confirm.svelte";
  import { renderCodex, type CodexLink } from "../lib/markdown";
  import { crumb } from "../lib/crumb.svelte";
  import { tabKeys } from "../lib/tabs";

  let { id }: { id: number } = $props();
  type Member = { user_id: number; username: string; role: string };
  let title = $state("");
  let role = $state("");
  let members = $state<Member[]>([]);
  let events = $state<TableEvent[]>([]);
  let status = $state("connecting");
  let text = $state("");
  // who a chat line goes to: everyone, the GMs, or one member's id as a whisper (T6.42)
  let chatTo = $state("all");
  // a spectator speaks to everyone or the GMs, and whispers to no player (review G14)
  const whisperable = $derived(role === "spectator" ? [] :
    members.filter((m) => m.user_id !== myId && m.role !== "dm" && m.role !== "codm"));
  // a member removed or made a GM leaves the list: the choice goes back to everyone (review G12)
  $effect(() => { if (chatTo !== "all" && chatTo !== "gm" && !whisperable.some((m) => String(m.user_id) === chatTo)) chatTo = "all"; });
  let expr = $state("d20");
  let label = $state("");
  let secret = $state(false);
  let error = $state("");
  let inviteRole = $state("player");
  let tab = $state<"table" | "sessions" | "characters" | "party" | "codex" | "encounters" | "compendium">("table");
  let partyChanges = $state(0);
  // something the server did to a sheet: a rest, a spend, a cast (T6.18); `char` when it names one (review S9)
  let sheetChanges = $state<{ n: number; char: number | null }>({ n: 0, char: null });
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
                                "rest.taken", "rest.hit_die", "rest.finished", "loot.awarded", "xp.awarded", "level.granted", "recap.published",
                                "timer.ended", "handout.shown", "codex.quest"]);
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
    !(e.type === "handout.shown" && !e.payload.to) &&              // a handout for the table opens; one for a player is logged (T6.42)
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
  let here = $state(new Set<number>());         // the members with the table open (T7.17)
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
    crumb.campaign = c.title; crumb.id = cid;            // the header's breadcrumb (T6.15)
  }
  $effect(() => () => { crumb.campaign = ""; crumb.id = null; });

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
                          if (live && e.actor && LOGGED.has(e.type) && !charName.has(e.actor) && !owners.has(e.actor) && !gmIds.has(e.actor)) refreshChars();   // review L3
                          if (e.type.startsWith("codex.")) codexChanges += 1;
                          if (e.type === "time.advanced" || e.type === "weather.changed") loadDate();
                          if (e.type.startsWith("session.") || e.type.startsWith("recap.") || e.type === "plan.ticked") sessionChanges += 1;
                          if (/^(session|recap|rest|loot|xp|level|time|weather|codex|handout|rolltable)\./.test(e.type) ||
                              e.type === "chat" || e.type === "roll" || e.type === "note") recordChanges += 1;
                          if (/^(rest|loot|xp|level)\./.test(e.type)) partyChanges += 1;
                          if (/^(rest|loot|xp|level)\./.test(e.type)) sheetChanges = { n: sheetChanges.n + 1, char: null };
                          else if ((e.type === "note" && e.payload.char) || (e.type === "roll" && e.payload.card?.spell?.char))
                            sheetChanges = { n: sheetChanges.n + 1, char: e.payload.char ?? e.payload.card.spell.char };
                          if (e.type === "audio.changed") audioChanges += 1;
                          if (e.type === "map.render") mapChanges += 1;
                          if (/^(scene|token|drawing|table|initiative|fog|walls|door|template|save)/.test(e.type)) tableChanges += 1;
                        },
                        (s, detail) => {
                          status = s;
                          if (s === "open" && detail) { role = detail; myId = t.userId; tableChanges += 1; }
                          if (s === "closed" && detail) { error = detail; ended = true; }
                        });
    t.onTransient = (m) => {
      if (m.type === "presence") here = new Set(m.users);
      if (m.type === "point") lastPoint = { ...m, at: performance.now() };
      // someone joined through an invite (T6.15), changed role or was removed (review P10)
      if (m.type === "member" || m.type === "member.gone") refreshMembers();
    };
    t.start();
    table = t;
    return () => t.stop();
  });

  async function sendChat(e: SubmitEvent) {
    e.preventDefault();
    if (!text.trim()) return;
    error = "";
    const to = chatTo === "all" || chatTo === "gm" ? chatTo : Number(chatTo);
    try { await table!.send({ type: "chat", text, to }); text = ""; }
    catch (err) { error = String(err); }
  }

  // advantage or disadvantage for the next d20 roll, from anywhere; back to normal after one (P6-D3)
  let rollMode = $state<"" | "adv" | "dis">("");
  // `cond` is the mode the roller's own conditions put on the roll (T6.20); with the switch's opposite they cancel
  function modeFor(x: string, kind?: CardKind, cond?: "adv" | "dis"): { mode?: "adv" | "dis" } {
    if (!takesMode(x, kind) || (!rollMode && !cond)) return {};
    const m = rollMode;
    rollMode = "";
    const got = m && cond && m !== cond ? "" : (m || cond || "");
    return { ...(got ? { mode: got } : {}), ...(m ? { sticky: m } : {}) } as { mode?: "adv" | "dis" };
  }
  const restore = (m: any) => { if (m.sticky) rollMode = m.sticky; };

  async function sendRoll(e?: SubmitEvent) {
    e?.preventDefault();
    error = "";
    const m: any = modeFor(expr);
    try { await table!.send({ type: "roll", expr, label, secret, ...(m.mode ? { mode: m.mode } : {}) }); }
    catch (err) { error = String(err); restore(m); }
  }

  async function quick(x: string) { expr = x; await sendRoll(); }

  // Rolls from stat blocks and cards go to the table; GMs roll them in secret unless they untick it.
  // Damage cards aimed at a token can be applied from the log (T3.11): GMs to anything, a player to their PC
  let ownPcs = $state<number[]>([]);
  let mult = $state<Record<number, string>>({});
  let ko = $state<Record<number, boolean>>({});               // knock out instead of killing (T6.30)
  // keyed by the card's id, shared by every audience's copy of the roll (review C1); players get no amount
  // an undone application (T6.48) makes the card applicable again
  const applied = $derived.by(() => {
    const m = new Map<string, any>();
    for (const e of events) {
      if (e.type === "damage.applied") m.set(e.payload.card_id, e.payload);
      else if (e.type === "damage.undone") m.delete(e.payload.card_id);
    }
    return m;
  });
  async function applyCard(seq: number, tid: number) {
    error = "";
    const m = mult[seq];
    try { await api("POST", `/api/campaigns/${id}/tokens/${tid}/damage`, { card: seq, ...(m ? { multiplier: Number(m) } : {}),
                                                                           ...(ko[seq] ? { ko: true } : {}) }); }
    catch (err) { error = (err as Error).message; }
  }

  async function rollFrom(e: string, l: string, kind?: CardKind, target?: string | number, extra?: CardExtra): Promise<boolean> {
    error = "";
    const { mode: cond, ...rest } = extra ?? {};
    const card = kind ? { card: { kind, ...(target !== undefined && target !== "" ? { target } : {}), ...rest } } : {};
    // an attack on a token: the server nets every source once (review N4), so the switch goes as the roller's
    // pick and the sheet's own conditions as `own`, which counts only when the server can't tell the attacker
    const aimed = kind === "attack" && typeof target === "number";
    const m: any = modeFor(e, kind, aimed ? undefined : cond);
    const own = aimed && cond && takesMode(e, kind) ? { own: cond } : {};
    try { await table!.send({ type: "roll", expr: e, label: l, secret: isGm && secret, ...card, ...(m.mode ? { mode: m.mode } : {}), ...own });
          lastRoll = l; return true; }
    catch (err) { error = String(err); restore(m); return false; }
  }

  // a spell cast from a sheet (T6.17): the server spends the slot and rolls; the switch applies to an attack
  async function castFrom(msg: Record<string, unknown>, d20: boolean, cond?: "adv" | "dis"): Promise<string> {
    // aimed at a token, the server nets the caster's conditions itself, so they go as `own` (review R12)
    const aimed = d20 && Array.isArray(msg.targets);
    const m: any = d20 ? modeFor("d20", "attack", aimed ? undefined : cond) : {};
    try { await table!.send({ type: "cast", ...msg, ...(m.mode ? { mode: m.mode } : {}), ...(aimed && cond ? { own: cond } : {}) }); return ""; }
    catch (err) { restore(m); return String(err); }
  }

  // a handout the DM shows to the table opens for everyone (T2.13)
  // a native <dialog> (T6.12): Escape and the backdrop close it, focus goes in and comes back, and the
  // handout's own text is under its picture
  let handout = $state<{ title: string; url: string; html: string } | null>(null);
  let handoutSeq = 0;
  let handoutEl: HTMLDialogElement | undefined = $state();
  let handoutBack: HTMLElement | null = null;
  async function showHandout(path: string, title: string) {
    const mine = ++handoutSeq;                  // only the newest handout opens (review F9)
    const enc = path.split("/").map(encodeURIComponent).join("/");
    try {
      const [res, entry] = await Promise.all([
        fetch(`/api/campaigns/${id}/codex-image/${enc}`, { headers: { Authorization: `Bearer ${token() ?? ""}` } }),
        // what the table is shown is the players' version, for a co-DM too: no secret blocks (review P1)
        api("GET", `/api/campaigns/${id}/codex-print?path=${encodeURIComponent(path)}&version=players`)
          .then((r: any) => r.entries?.[0] ?? null).catch(() => null)]);
      if (!res.ok || mine !== handoutSeq) return;
      const blob = await res.blob();
      if (mine !== handoutSeq) return;
      if (handout) URL.revokeObjectURL(handout.url);
      // the text without its title heading, which the dialog already shows; links don't navigate from here
      const body = entry ? String(entry.text).replace(/^\s*#\s+.*\n?/, "") : "";
      const links = (entry?.links ?? []).map((l: CodexLink) => ({ ...l, resolved: null }));
      if (!handout) handoutBack = document.activeElement as HTMLElement | null;
      handout = { title, url: URL.createObjectURL(blob), html: body.trim() ? renderCodex(body, links) : "" };
    } catch { /* a handout that fails to load just doesn't open */ }
  }
  function closeHandout() {
    if (handoutEl?.open) handoutEl.close();           // the page is inert under an open dialog, so close first
    if (handout) URL.revokeObjectURL(handout.url);
    handout = null;
    handoutBack?.focus?.();
    handoutBack = null;
  }
  $effect(() => {
    if (handout && handoutEl && !handoutEl.open) {
      handoutEl.showModal();
      handoutEl.querySelector<HTMLButtonElement>("[data-testid=handout-close]")?.focus();
    }
  });

  // members (T6.40): the DM changes a role, removes someone, or makes a one-time password reset link
  let resetFor = $state<{ uid: number; name: string; url: string; hours: number } | null>(null);
  let memberError = $state("");
  async function setRole(m: Member, r: string) {
    memberError = "";
    try { await api("PATCH", `/api/campaigns/${id}/members/${m.user_id}`, { role: r }); await load(id); }
    catch (err) { memberError = (err as Error).message; await load(id); }
  }
  async function removeMember(m: Member) {
    if (!await ask({ title: `Remove ${m.username}?`, body: "They leave this campaign at once. Their characters stay with the campaign.",
                     ok: "Remove", danger: true })) return;
    memberError = "";
    try { await api("DELETE", `/api/campaigns/${id}/members/${m.user_id}`); await load(id); }
    catch (err) { memberError = (err as Error).message; }
  }
  async function resetLink(m: Member) {
    memberError = ""; resetFor = null;
    try {
      const r = await api("POST", `/api/campaigns/${id}/members/${m.user_id}/reset-link`);
      resetFor = { uid: m.user_id, name: m.username, url: r.url.startsWith("/") ? `${location.origin}${r.url}` : r.url, hours: r.hours };
    } catch (err) { memberError = (err as Error).message; }
  }

  // this member's own saved rolls, beside the dice box (T6.43)
  let myMacros = $state<any[]>([]);
  let macrosOpen = $state(false);
  $effect(() => { const cid = id; api("GET", `/api/campaigns/${cid}/macros`).then((m) => (myMacros = m)).catch(() => {}); });
  async function saveMacros(next: any[]): Promise<boolean> {
    error = "";
    try { myMacros = await api("PUT", `/api/campaigns/${id}/macros`, next); return true; }
    catch (err) { error = (err as Error).message; return false; }
  }

  // deleting the campaign (T6.64): only the DM, with its title typed, and then back to the campaign list
  let deleteTyped = $state("");
  const spaced = (t: string) => t.trim().split(/\s+/).join(" ");
  const sameTitle = $derived(spaced(deleteTyped) !== "" && spaced(deleteTyped) === spaced(title));
  let deleteError = $state("");
  async function deleteCampaign() {
    deleteError = "";
    try {
      await api("DELETE", `/api/campaigns/${id}`, { confirm: deleteTyped });
      location.hash = "/";
    } catch (err) { deleteError = (err as Error).message; }
  }

  async function makeInvite() {
    inviteUrl = "";                       // the last link may be used up, or for another role
    const r = await api("POST", `/api/campaigns/${id}/invites`, { role: inviteRole });
    inviteUrl = r.url.startsWith("/") ? `${location.origin}${r.url}` : r.url;
  }

  // the damage under an attack card, rolled once, at the attack's target, doubled on a natural 20 (P6-D4)
  let damaged = $state(new Set<string>());
  async function rollDamage(e: TableEvent) {
    const c = e.payload.card;
    damaged = new Set([...damaged, c.id]);
    const base = String(e.payload.label ?? "").replace(/ attack$/, "");
    // several types are one hit (T7.16): one card, applied once, so one concentration save
    const ds = c.damage as AttackDamage[];
    const what = ds.length > 1 ? { damage: ds } : { ...(ds[0].type ? { type: ds[0].type } : {}), ...(ds[0].magical ? { magical: true } : {}) };
    const sent = await rollFrom(ds.map((d) => d.expr).join(" + "), `${base} damage${c.crit ? " (critical)" : ""}`, "damage", c.target_id,
                                { ...what, ...(c.crit ? { crit: true } : {}), ...(c.by ? { by: c.by } : {}) });
    if (!sent) damaged = new Set([...damaged].filter((x) => x !== c.id));   // nothing went out: offer it again (F6)
  }
  // a lost connection after it was open shows a banner until it's back (T6.3)
  let wasOpen = $state(false);
  let ended = $state(false);                    // closed for good (removed, logged out): no banner, the error says why
  $effect(() => { if (status === "open") wasOpen = true; });

  // the log names a player's character when they have exactly one (T6.10); the account name goes beside it
  let chars = $state<{ id: number; name: string; owner: number }[]>([]);
  async function loadChars() { try { chars = await api("GET", `/api/campaigns/${id}/characters`); } catch { /* keep the old list */ } }
  // a line from someone whose one character isn't known yet (made since the list loaded): look again, at most
  // every few seconds (review L3)
  let charsAt = -Infinity;
  // a GM, or someone whose characters are already known, isn't a reason to look again (review P2)
  const owners = $derived(new Set(chars.map((c) => c.owner)));
  const gmIds = $derived(new Set(members.filter((m) => m.role === "dm" || m.role === "codm").map((m) => m.user_id)));
  function refreshChars() {
    if (performance.now() - charsAt < 3000) return;
    charsAt = performance.now();
    loadChars();
  }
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

  // the bottom bar on a phone has room for short names (T6.14)
  // the tabs this viewer has; a tab that goes (a GM demoted off Party) sends the page back to the table, so one
  // tab stays in the Tab order (review P6)
  const tabList = $derived<[string, string][]>([["table", "Table"], ["sessions", "Sessions"], ["characters", "Characters"],
    ...(isGm ? [["party", "Party"]] as [string, string][] : []), ["codex", "Codex"],
    ...(isGm ? [["encounters", "Encounters"]] as [string, string][] : []), ["compendium", "Compendium"]]);
  $effect(() => { if (!tabList.some(([k]) => k === tab)) tab = "table"; });
  const SHORT: Record<string, string> = { characters: "Sheets", encounters: "Fights", compendium: "Lookup" };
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

<svelte:window onkeydown={(k) => {
  // Escape closes the top thing only: an open dialog (handout, confirm) takes it first (review P9)
  if (k.key === "Escape" && screenOpen && !document.querySelector("dialog[open]")) screenOpen = false; }} />

{#if handout}
  <dialog class="handout" bind:this={handoutEl} aria-labelledby="handout-title" data-testid="handout-modal"
          oncancel={(e) => { e.preventDefault(); closeHandout(); }}
          onclick={(e) => { if (e.target === handoutEl) closeHandout(); }}>
    <div class="sheet parchment stack">
      <div class="row hhead"><h3 id="handout-title" class="serif">{handout.title}</h3><span class="spacer"></span>
        <button onclick={closeHandout} data-testid="handout-close">Close</button></div>
      <img src={handout.url} alt={handout.title} />
      <!-- markdown-it with html off: book text is escaped, never run -->
      {#if handout.html}<div class="htext serif" data-testid="handout-text">{@html handout.html}</div>{/if}
    </div>
  </dialog>
{/if}

<!-- damage a spell deals after it's cast (T6.72): the caster's player, whoever cast it (review R11), or a GM rolls
     it when it happens, as often as it does. Damage that needs a hit rolls its attack first -->
{#snippet later(e: TableEvent, sp: any)}
  {#if sp?.later}
    {#each [sp.later, ...(sp.later.also ?? [])] as l}
      {@const dmg = { ...(l.type ? { type: l.type } : {}), magical: true }}
      <span class="later small-text" data-testid="card-later-when">later: {l.expr}{l.type ? ` ${l.type}` : ""}{l.save
        ? `, DC ${l.dc} ${String(l.save).toUpperCase()} save${l.half ? " for half" : ""}` : ""}, when {l.when}</span>
      {#if isGm || e.actor === myId || chars.some((x) => x.id === sp.char && x.owner === myId)}
        <button class="small" onclick={() => l.to_hit !== undefined
                  ? rollFrom(`d20${signed(l.to_hit)}`, `${sp.name} attack`, "attack", undefined, { damage: [{ expr: l.expr, ...dmg }] })
                  : rollFrom(l.expr, `${sp.name} damage`, "damage", undefined, dmg)}
                data-testid="card-later">{l.to_hit !== undefined ? "Roll attack" : "Roll damage"}</button>
      {/if}
    {/each}
  {/if}
{/snippet}

{#snippet rail()}
  <RestPrompt campaign={id} changes={partyChanges} />
  <section class="talkbox panel" aria-label="Log, chat and dice">
  <div class="panel log" data-testid="log" bind:this={logEl} onscroll={onLogScroll}>
    {#each logged as e (e.seq)}
      <div class="line" class:private={e.audience === "gm" || (isGm && e.audience.startsWith("gm+") && e.payload?.to !== "user")}
           class:whisper={e.payload?.to === "user" || (!isGm && e.audience.startsWith("gm+"))} data-testid="log-line">
        <span class="who" data-testid="log-who">{who(e)}{#if account(e)}<span class="acct">{account(e)}</span>{/if}</span>
        {#if e.type === "chat"}
          <span>{e.payload.text}</span>{#if e.payload.to === "gm"}<span class="tag">to GM</span>
          {:else if e.payload.to === "user"}<span class="tag gm" data-testid="log-whisper">{e.payload.to_user === myId ? "whispers to you" : `whisper to ${e.payload.to_name}`}</span>{/if}
        {:else if e.type === "codex.revealed"}
          <span class="muted">revealed {e.payload.secret ? "a secret in" : ""} “{e.payload.title}” in the codex{e.payload.to
            ? (e.payload.to === myId ? ", to you alone" : ` to ${names.get(e.payload.to) ?? "one player"} alone`) : ""}</span>
        {:else if e.type === "codex.quest"}
          <span class="muted" data-testid="log-quest">quest “{e.payload.title}”: {e.payload.status}</span>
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
        {:else if e.type === "timer.ended"}
          <span class="turn" data-testid="log-timer">time's up: {e.payload.label}</span>
          {#if e.audience === "gm"}<span class="tag">GM only</span>{/if}
        {:else if e.type === "handout.shown"}
          <span class="muted" data-testid="log-handout">shows {e.payload.to ? (e.payload.to === myId ? "you" : names.get(e.payload.to) ?? "one player") : "the table"} “{e.payload.title}”</span>
        {:else if e.type === "note"}
          <span class="muted" data-testid="log-note">{e.payload.text}</span>
          {@render later(e, e.payload.spell)}
        {:else if e.type === "initiative.changed"}
          <span class="turn" data-testid="log-turn">round {e.payload.round}: {e.payload.turn}'s turn</span>
        {:else if e.type === "roll" && e.payload.card}
          {@const c = e.payload.card}
          <span class="card" class:crit={c.crit} class:fumble={c.fumble} data-testid="roll-card">
            <span class="kind">{c.kind}</span>
            {e.payload.label ? `${e.payload.label}` : ""}{c.target ? ` vs ${c.target}` : ""}{#if e.payload.total !== undefined}:
            <strong>{e.payload.total}</strong>{/if}
            {#if c.crit_why}<span class="tag hit nat" data-testid="card-crit">critical hit</span>
            {:else if c.crit}<span class="tag hit nat">natural 20</span>{:else if c.fumble}<span class="tag bad nat">natural 1</span>{/if}
            {#if c.hit !== undefined}<span class="tag verdict" class:hit={c.hit} class:bad={c.hit === false} data-testid="card-verdict">{c.hit ? "hit" : "miss"}</span>{/if}
            {#if c.ac !== undefined}<span class="muted small-text" data-testid="card-ac">AC {c.ac}{c.cover && c.cover !== "total" ? " with cover" : ""}</span>{/if}
            {#if c.cover}<span class="tag" data-testid="card-cover">{c.cover === "half" ? "half cover, +2 AC" : c.cover === "total" ? "total cover" : "¾ cover, +5 AC"}</span>{/if}
            {#if c.effects?.length || c.crit_why}
              <!-- why the roll had advantage or disadvantage, from the target's conditions (T6.29) -->
              <span class="why small-text" data-testid="card-why">{[...(c.effects ?? []).map((x: any) =>
                x.mode === "adv" ? `advantage: ${x.why}` : x.mode === "dis" ? `disadvantage: ${x.why}` : x.why),
                ...(c.crit_why ? [`a hit is a critical hit: ${c.crit_why}`] : [])].join("; ")}</span>
            {/if}
            {#if c.kind === "attack" && c.damage && c.hit !== false && (isGm || e.actor === myId)}
              {#if damaged.has(c.id)}<span class="tag" data-testid="card-damage-rolled">damage rolled</span>
              {:else}<button class="small" onclick={() => rollDamage(e)} data-testid="card-damage">{c.crit ? "Critical damage" : "Damage"}</button>{/if}
            {/if}
            {#if c.parts}<span class="muted small-text" data-testid="card-parts">{c.parts.map((p: any) =>
              `${p.amount} ${p.type ?? "untyped"}${p.magical ? " (magical)" : ""}`).join(", ")}</span>{/if}
            {#if c.type}<span class="muted small-text">{c.type}{c.magical ? " (magical)" : ""}</span>{/if}
            {#if c.dc}<span class="tag" data-testid="card-dc">DC {c.dc} {String(c.dc_type ?? "").toUpperCase()} save</span>{/if}
            {#if c.spell?.concentration}<span class="tag" title="concentration">concentrating</span>{/if}
            {@render later(e, c.spell)}
            {#if c.result}<span class="tag" data-testid="card-result">{c.result}</span>{/if}
            <span class="muted">{e.payload.text}</span>
            {#if c.kind === "damage" && c.target_id}
              {#if applied.has(c.id)}
                <span class="tag" data-testid="card-applied">applied{applied.get(c.id)?.amount !== undefined ? ` ${applied.get(c.id)?.amount}` : ""}</span>
              {:else if isGm || ownPcs.includes(c.target_id)}
                {#if isGm}<select class="small" bind:value={mult[e.seq]} title="multiplier" aria-label="Damage multiplier" data-testid="card-mult">
                  <option value="">auto</option><option value="0">×0</option><option value="0.5">×½</option>
                  <option value="1">×1</option><option value="2">×2</option></select>{/if}
                {#if isGm}<label class="small-text" title="A melee hit that drops it to 0 knocks it out instead"><input type="checkbox"
                  bind:checked={ko[e.seq]} data-testid="card-ko" /> KO</label>{/if}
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
    <input class="grow" placeholder={chatTo === "all" ? "Say something" : chatTo === "gm" ? "To the GM" : "A whisper"} aria-label="Chat message"
           bind:value={text} data-testid="chat-input" />
    <select class="small to" bind:value={chatTo} aria-label="Send to" title="A whisper reaches one person, and the GMs see it too"
            data-testid="chat-to">
      <option value="all">everyone</option><option value="gm">GM</option>
      {#each whisperable as m (m.user_id)}
        <option value={String(m.user_id)}>{charName.get(m.user_id) ?? m.username} (whisper)</option>{/each}
    </select>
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
      <!-- saved rolls sit with the quick rolls, so they cost the rail no height until edited (T6.43) -->
      {#each myMacros as m, i (i + m.name)}
        <button class="small mine" title={m.expr} data-testid="my-macro-quick"
                onclick={() => rollFrom(m.expr, m.name, m.kind || undefined, undefined, m.type ? { type: m.type } : undefined)}>{m.name}</button>
      {/each}
      <button class="small quiet" aria-expanded={macrosOpen} onclick={() => (macrosOpen = !macrosOpen)}
              title="Save a roll you make often" data-testid="my-macros-toggle">{myMacros.length ? "edit saved" : "+ saved roll"}</button>
    </div>
    {#if macrosOpen}
      <div class="saved" data-testid="my-macros-box">
        <Macros macros={myMacros} save={saveMacros} roll={rollFrom} tid="my-macro" />
      </div>
    {/if}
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
      <h2 class="serif ctitle">{title}</h2><span class="chip role">{role}</span>
      {#if today}<span class="date"><span data-testid="today">{today.weekday}, {today.label}</span>
        <span class="tabular" data-testid="clock">{today.time}</span></span>{/if}
      {#if weather}<span class="date" data-testid="weather">{weather}</span>{/if}
      {#if today && isGm}<button class="small" onclick={() => advance(1)} data-testid="day-plus">+1 day</button>{/if}
      <span class="spacer"></span>
      {#if role !== "spectator"}
        <span class="seg modes" role="group" aria-label="Next d20 roll">
          {#each [["", "Normal"], ["adv", "Advantage"], ["dis", "Disadvantage"]] as [m, l]}
            <button class="small toggle" aria-pressed={rollMode === m} onclick={() => (rollMode = m as any)} aria-label={l}
                    data-testid={`roll-mode-${m || "normal"}`}><span class="long">{l}</span><span class="short" aria-hidden="true">{l.slice(0, m ? 3 : 6)}</span></button>
          {/each}
        </span>
      {/if}
      <button class="small toggle" aria-pressed={screenOpen} aria-expanded={screenOpen} aria-controls="dm-screen-drawer"
              onclick={() => (screenOpen = !screenOpen)} data-testid="screen-open">Screen</button>
      <span class="status" class:ok={status === "open"} data-testid="status">{status}</span>
    </div>
    <!-- on phones this is a bar along the bottom of the screen (T6.14) -->
    <div role="tablist" aria-label="Campaign" class="tabs" class:many={tabList.length > 5} tabindex="-1" onkeydown={tabKeys} data-testid="campaign-tabs">
      {#each tabList as [k, l] (k)}
        <button role="tab" id={`ctab-${k}`} aria-selected={tab === k} aria-controls="campaign-panel" tabindex={tab === k ? 0 : -1}
                onclick={() => (tab = k as any)} data-testid={`tab-${k}`}><span class="lbl-long">{l}</span><span class="lbl-short" aria-hidden="true">{SHORT[k] ?? l}</span>{#if k === "table" && unread}<span class="chip unread" aria-label={`${unread} new`} data-testid="unread">{unread}</span>{/if}</button>
      {/each}
    </div>
  </div>

  <div class="body">
    <div class="content" id="campaign-panel" role="tabpanel" aria-labelledby={`ctab-${tab}`}>
      {#if tab === "compendium"}
        <Compendium campaign={id} roll={rollFrom} />
      {:else if tab === "encounters"}
        <Encounters campaign={id} />
      {:else if tab === "sessions"}
        <Sessions campaign={id} {isGm} changes={sessionChanges} record={recordChanges} />
      {:else if tab === "codex"}
        <Codex campaign={id} {isGm} changes={codexChanges} {members} />
      {:else if tab === "characters"}
        <Characters campaign={id} me={myId} {isGm} roll={rollFrom} cast={castFrom} changes={sheetChanges} />
      {:else if tab === "party"}
        <Party campaign={id} changes={partyChanges} />
      {/if}
      <div class="tableview" class:hidden={tab !== "table"}>
        <MapView campaign={id} {isGm} {members} changes={tableChanges} {mapChanges} me={myId} send={sendTable} point={lastPoint} roll={rollFrom}
                 bind:ownPcs bind:myTurn {rail}
                 guide={{ invite: () => { screenOpen = true; queueMicrotask(() => document.querySelector<HTMLElement>("[data-testid=invite-make]")?.focus()); },
                          characters: () => (tab = "characters") }} />
      </div>
    </div>

    <aside class="drawer stack" id="dm-screen-drawer" class:hidden={!screenOpen} aria-label="Screen" data-testid="screen-drawer">
      <div class="row"><h3 class="serif">Screen</h3><span class="spacer"></span>
        <button class="quiet small" onclick={() => (screenOpen = false)} aria-label="Close the screen">Close</button></div>
      {#if isGm}<AudioPanel campaign={id} changes={audioChanges} />{/if}
      <DmScreen campaign={id} {isGm} {today} {weather} {weatherTable} showBuilder={() => (tab = "encounters")} />
      <div class="panel stack">
        <h3>At the table</h3>
        {#if today}<p class="muted small-text when">{today.weekday}, {today.label}{today.time ? `, ${today.time}` : ""}{weather ? ` · ${weather}` : ""}</p>{/if}
        {#each members as m (m.user_id)}
          <div class="row member" data-testid="member" data-name={m.username}>
            {#if status === "open"}<span class="here" class:on={here.has(m.user_id)} role="img" data-testid="member-here" data-here={here.has(m.user_id)}
                  aria-label={here.has(m.user_id) ? "here" : "away"} title={here.has(m.user_id) ? "Has the table open" : "Not connected"}></span>{/if}
            <span>{m.username}</span>{#if charName.get(m.user_id)}<span class="muted">{charName.get(m.user_id)}</span>{/if}
            {#if role === "dm" && m.user_id !== myId}
              <span class="ctl row">
              <select class="small" value={m.role} aria-label={`${m.username}'s role`} onchange={(e) => setRole(m, (e.target as HTMLSelectElement).value)}
                      data-testid="member-role">
                <option value="codm">co-DM</option><option value="player">player</option><option value="spectator">spectator</option></select>
              <button class="small quiet" onclick={() => resetLink(m)} title="A one-time link that lets them set a new password"
                      aria-label={`Reset link for ${m.username}`} data-testid="member-reset">Reset link</button>
              <button class="small quiet danger-text" onclick={() => removeMember(m)} aria-label={`Remove ${m.username}`}
                      data-testid="member-remove">Remove</button>
              </span>
            {:else}<span class="spacer"></span><span class="chip">{m.role === "codm" ? "co-DM" : m.role}</span>{/if}
          </div>
        {/each}
        {#if memberError}<p class="error small-text" role="alert" data-testid="member-error">{memberError}</p>{/if}
        {#if resetFor}
          <div class="stack resetbox" data-testid="reset-box">
            <p class="small-text">Give this link to <b>{resetFor.name}</b> yourself. It works once and runs out in {resetFor.hours} hours.
              You never see their new password.</p>
            <input readonly value={resetFor.url} aria-label={`Password reset link for ${resetFor.name}`} data-testid="reset-url"
                   onfocus={(e) => (e.target as HTMLInputElement).select()} />
            <button class="small quiet" onclick={() => (resetFor = null)}>Done</button>
          </div>
        {/if}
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
      {#if role === "dm"}
        <!-- deleting the campaign (T6.64): the DM types its title; its folder stays on disk -->
        <details class="panel stack" data-testid="campaign-delete">
          <summary class="small-text">Delete this campaign</summary>
          <p class="small-text muted">Removes its characters, scenes, tokens, log, sessions, timers and everything else the
            server keeps for it, for everyone. The campaign folder stays on disk and can be opened again, empty.</p>
          <label class="stack small-text"><span>Type <b>{title}</b> to confirm</span>
            <input bind:value={deleteTyped} autocomplete="off" data-testid="campaign-delete-title" /></label>
          <div class="row delete-go"><button class="danger" disabled={!sameTitle} onclick={deleteCampaign}
                  data-testid="campaign-delete-go">Delete the campaign</button></div>
          {#if deleteError}<p class="error small-text" role="alert">{deleteError}</p>{/if}
        </details>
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
  .line.private, .line.whisper { color: var(--arcane); }
  .line.private::before { content: "GM"; font-size: 0.65rem; border: 1px solid var(--arcane); border-radius: 3px; padding: 0 0.2rem;
                          margin-right: 0.3rem; }
  .who { font-weight: 600; color: var(--text); }
  .acct { font-weight: 400; color: var(--muted); font-size: var(--fs-cap); margin-left: 0.3rem; }
  .talk .grow, .dice .grow { min-width: 5rem; }
  .dice .expr { width: 7.5rem; }
  .check { gap: 0.25rem; font-size: var(--fs-sm); }
  .quick { gap: var(--s1); }
  .quick button { padding: 0.1rem 0.45rem; }
  .talk select.to { max-width: 9rem; }
  .quick .mine { border-color: var(--brass); color: var(--brass); }
  .saved { padding-top: var(--s1); }
  .member { gap: var(--s1) var(--s2); }
  .member .ctl { margin-left: auto; gap: var(--s1); flex-wrap: nowrap; }
  .member .ctl button { padding-inline: 0.35rem; }
  .danger-text { color: var(--blood); }
  .resetbox { border-left: 3px solid var(--brass); padding-left: var(--s2); gap: var(--s2); }
  .resetbox p { margin: 0; }
  .card { border-left: 3px solid var(--brass); padding-left: 0.4rem; }
  .card.crit { border-color: var(--verdigris); }
  .card.fumble { border-color: var(--blood); }
  /* hit and miss, crits and fumbles carry a mark as well as a colour (T6.13) */
  .verdict.hit::before { content: "✓ "; }
  .verdict.bad::before { content: "✗ "; }
  .nat.hit::before { content: "★ "; }
  .nat.bad::before { content: "☠ "; }
  .card .why { display: block; color: var(--muted); font-style: italic; }
  .later { display: block; color: var(--muted); }
  .short, .lbl-short { display: none; }
  @media (max-width: 1100px) {
    .long { display: none; }
    .short { display: inline; }
  }
  .kind { font-size: var(--fs-cap); text-transform: uppercase; letter-spacing: 0.05em; color: var(--muted); margin-right: 0.3rem; }
  .turn { color: var(--brass); font-weight: 600; }

  /* the handout: parchment in a native dialog; the dialog itself has no padding, so a click on it is a click
     on the backdrop */
  .handout { padding: 0; border: 0; background: transparent; color: var(--parch-ink);
             width: min(44rem, calc(100vw - 2rem)); max-height: calc(100vh - 2rem); overflow: visible; }
  .handout::backdrop { background: rgba(0, 0, 0, 0.72); }
  .handout .sheet { padding: var(--s4) var(--s5) var(--s5); border-radius: var(--r-panel); box-shadow: var(--shadow-float);
                    max-height: calc(100vh - 2rem); overflow: auto; gap: var(--s3); }
  .hhead h3 { margin: 0; color: var(--rubric); font-size: var(--fs-xl); }
  .handout img { max-width: 100%; max-height: 60vh; object-fit: contain; align-self: center; border-radius: 4px;
                 border: 1px solid var(--parch-muted); }
  .htext { font-size: var(--fs-md); line-height: 1.55; }
  .htext :global(p) { margin: 0 0 var(--s2); }
  .when { margin: 0; }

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
  /* phones (T6.14): the tabs are a bar along the bottom, the header row holds only the controls (the
     breadcrumb names the campaign), and toasts sit above the bar */
  @media (max-width: 600px) {
    .ctitle, .role, .date, .head .top > button[data-testid="day-plus"] {
      position: absolute !important; width: 1px; height: 1px; overflow: hidden; clip: rect(0 0 0 0); white-space: nowrap; }
    .lbl-long { position: absolute; width: 1px; height: 1px; overflow: hidden; clip: rect(0 0 0 0); white-space: nowrap; }
    .lbl-short { display: inline; }
    .head { border-bottom: 0; }
    .top { flex-wrap: nowrap; gap: var(--s2); }
    .tabs { position: fixed; left: 0; right: 0; bottom: 0; z-index: 30; margin: 0; gap: 0; flex-wrap: nowrap;
            overflow-x: auto; background: var(--surface); border-top: 1px solid var(--control);
            padding-bottom: env(safe-area-inset-bottom); box-shadow: 0 -6px 18px rgba(0, 0, 0, 0.45); }
    .tabs > button[role="tab"] { position: relative; flex: 1 0 auto; min-width: 3.4rem; min-height: 3.25rem; font-size: var(--fs-sm);
                                 box-shadow: inset 0 3px 0 transparent; padding: 0 var(--s2); }
    .tabs > button[role="tab"][aria-selected="true"] { box-shadow: inset 0 3px 0 var(--brass); color: var(--brass); }
    /* the DM's seven share the bar without scrolling it (review P5) */
    .tabs.many { overflow-x: hidden; }
    .tabs.many > button[role="tab"] { flex: 1 1 0; min-width: 0; padding: 0 1px; font-size: var(--fs-cap); letter-spacing: -0.01em; }
    :global(body:has(.campaign)) { padding-bottom: calc(3.5rem + env(safe-area-inset-bottom)); }
    .toasts, .toasts.beside-rail { bottom: calc(3.25rem + var(--s3)); }
    .turn-banner { font-size: var(--fs-base); padding: var(--s1) var(--s3); }
  }
  .delete-go { margin-top: var(--s2); }
  /* filled when they're here, an empty ring when not, so it reads without colour */
  .here { width: 0.6em; height: 0.6em; border-radius: 50%; border: 1px solid var(--hairline); flex: none; }
  .here.on { background: var(--verdigris); border-color: var(--verdigris); }
</style>
