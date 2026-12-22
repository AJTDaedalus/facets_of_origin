<script lang="ts">
  import { untrack } from "svelte";
  import { api, ApiError } from "../lib/api";
  import { ask } from "../lib/confirm.svelte";
  import { DAMAGE_TYPES, signed, type CardKind, type Caster, type Roller } from "../lib/fmt";
  import SpellCard from "./SpellCard.svelte";
  import Stabilise from "./Stabilise.svelte";
  import Macros from "./Macros.svelte";
  import Inventory from "./Inventory.svelte";

  let { campaign, id, roll, cast, changes = { n: 0, char: null }, isGm = false, me = 0, onChanged }:
    { campaign: number; id: number; roll: Roller; cast?: Caster; changes?: { n: number; char: number | null };
      isGm?: boolean; me?: number; onChanged?: () => void } = $props();
  const ABIL = ["str", "dex", "con", "int", "wis", "cha"];
  const CONDS = ["blinded", "charmed", "deafened", "frightened", "grappled", "incapacitated", "invisible",
                 "paralyzed", "petrified", "poisoned", "prone", "restrained", "stunned", "unconscious"];
  let c = $state<any>(null);
  let error = $state("");

  async function load(forId: number) {
    const got = await api("GET", `/api/campaigns/${campaign}/characters/${forId}`);
    if (forId === id) c = got;                     // ignore a late answer for a character no longer shown
  }
  // Switching characters clears the sheet first, so no edit can be made against the old one (review H10).
  $effect(() => { const forId = id; c = null; preview = null; castFor = null; armed = ""; useKeys = {}; load(forId); });
  // The server changed a sheet (a rest, a spend, a cast, a level): read it again, after any edit in flight (T6.18).
  let seen: number | null = null;
  $effect(() => {
    const n = changes.n, who = changes.char;
    untrack(() => {
      // only a change to this character, or one that names none (a rest, loot), reloads it (review S9)
      if (seen !== null && n !== seen && c && (who === null || who === id)) queue = queue.then(() => load(id)).catch(() => {});
      seen = n;
    });
  });

  const DEFENCES = ["resistances", "immunities", "vulnerabilities"] as const;
  const defence = (sh: any, t: string) => DEFENCES.find((k) => (sh[k] ?? []).includes(t)) ?? "";
  function setDefence(sh: any, t: string, to: string) {
    for (const k of DEFENCES) sh[k] = (sh[k] ?? []).filter((x: string) => x !== t);
    if (to) sh[to] = [...sh[to], t];
  }
  const DEF_WORD: Record<string, string> = { resistances: "resistant", immunities: "immune", vulnerabilities: "vulnerable" };
  // the sheet's own, with what worn items give (T7.2)
  const defenceLine = (sh: any) => DEFENCES.map((k) => [k, (k === "resistances" ? d?.resistances : null) ?? sh[k] ?? []] as const)
    .filter(([, ts]) => ts.length).map(([k, ts]) => `${DEF_WORD[k]}: ${ts.join(", ")}`).join("; ");

  // Edits run one after another, each on the sheet the last one returned (review H11).
  let queue: Promise<void> = Promise.resolve();
  // Resolves to whether the server took it, so a refused checkbox can be put back.
  function save(change: (sheet: any) => void): Promise<boolean> {
    const forId = id;
    let ok = false;
    queue = queue.then(async () => {
      if (!c || forId !== id) return;
      error = "";
      const sheet = structuredClone($state.snapshot(c.sheet));
      change(sheet);
      try {
        c = await api("PUT", `/api/campaigns/${campaign}/characters/${forId}`, { version: c.version, sheet });
        ok = true;
      } catch (err) {
        error = (err as Error).message;
        await load(forId);
      }
    });
    return queue.then(() => ok);
  }
  // a checkbox whose change the server may refuse (over a limit): put it back when it does
  const tick = (e: Event, change: (on: boolean) => (sheet: any) => void) => {
    const box = e.target as HTMLInputElement, on = box.checked;
    save(change(on)).then((ok) => { if (!ok) box.checked = !on; });
  };
  // A server-side change (a spend, inspiration): its answer is the new sheet.
  function act(path: string, body: object) {
    const forId = id;
    queue = queue.then(async () => {
      if (!c || forId !== id) return;
      error = "";
      try { c = await api("POST", `/api/campaigns/${campaign}/characters/${forId}${path}`, body); }
      catch (err) { error = (err as Error).message; }
    });
    return queue;
  }

  const d = $derived(c?.derived);
  const s = $derived(c?.sheet);
  type Mode = { mode: "adv" | "dis" | null; why: string; auto?: string } | undefined;
  // The character's own conditions put advantage or disadvantage on its rolls; the button says why (T6.20).
  const modeWord = (m: Mode) => !m ? "" : m.auto === "fail" ? `${m.why}: fails automatically` : m.mode ? `${m.mode === "dis" ? "disadvantage" : "advantage"}: ${m.why}` : m.why;
  // on a button, one word (the line under the stats gives the reason); a cancelled pair says "normal"
  const modeShort = (m: Mode) => !m?.why ? "" : m.auto === "fail" ? "auto-fail" : m.mode === "dis" ? "disadvantage"
    : m.mode === "adv" ? "advantage" : "normal";
  const withMode = (m: Mode, extra: object = {}) => (m?.mode ? { ...extra, mode: m.mode } : extra);
  const r = (expr: string, label: string, kind?: CardKind, m?: Mode) =>
    roll(expr, `${s.name}: ${label}`, kind, undefined, withMode(m) as any);
  // a maneuver (T6.74) picked for the next attack or damage roll: the server spends its die first, then the
  // die rides on the roll; a maneuver whose die stands alone rolls on its own card
  let armed = $state<string>("");
  const armedM = $derived((d?.maneuvers ?? []).find((m: any) => m.slug === armed) ?? null);
  // one tap spends one die at most (review R6): `spending` is set before anything is awaited, so a second tap does
  // nothing, and each use has a key the server takes once, kept for a new try when the answer didn't arrive
  let spending = $state(false);
  let useKeys: Record<string, string> = {};
  async function spendManeuver(m: any): Promise<boolean> {
    const forId = id;
    const key = (useKeys[m.slug] ??= Array.from(crypto.getRandomValues(new Uint8Array(12)), (b) => b.toString(16).padStart(2, "0")).join(""));
    error = "";
    try {
      const got = await api("POST", `/api/campaigns/${campaign}/characters/${forId}/maneuvers/${m.slug}`, { key });
      if (forId === id) { c = got; delete useKeys[m.slug]; }        // a sheet opened meanwhile stays as it is
      return true;
    } catch (err) {
      if (forId === id) {
        error = (err as Error).message;
        if (err instanceof ApiError) { delete useKeys[m.slug]; load(forId).catch(() => {}); }
      }
      return false;
    }
  }
  async function rollWith(kind: "attack" | "damage", expr: string, label: string, go: (e: string, l: string) => unknown) {
    if (spending) return;
    const m = armedM, forId = id;
    if (!m || m.adds !== kind || !m.die) { go(expr, label); return; }
    spending = true;
    armed = "";
    try {
      if (await spendManeuver(m)) go(`${expr}+1${m.die}`, `${label} + ${m.name}`);
      else if (forId === id && m.left > 0) armed = m.slug;            // refused: ready still, for another try
    } finally { spending = false; }
  }
  async function maneuverAlone(m: any) {
    if (spending) return;
    const who = s.name;
    spending = true;
    try { if (await spendManeuver(m)) roll(`1${m.die ?? "d6"}`, `${who}: ${m.name}`, "check"); }
    finally { spending = false; }
  }
  const typed = (a: any) => ({ ...(a.damage_type ? { type: a.damage_type } : {}), ...(a.magical ? { magical: true } : {}) });
  const skillName = (k: string) => k.replace(/-/g, " ");
  const am = $derived<Mode>(d?.roll_modes?.attack);
  const cm = $derived<Mode>(d?.roll_modes?.check);
  // initiative is a Dex check, with advantage from Feral Instinct and the like (T6.61)
  const im = $derived<Mode>(d?.roll_modes?.initiative ?? d?.roll_modes?.check);

  // --- spells (T6.16, T6.17) ----------------------------------------------------------------------------
  const casters = $derived(d ? Object.keys(d.spell_limits ?? {}) : []);
  const byLevel = $derived.by(() => {
    const out = new Map<number, any[]>();
    for (const sp of d?.spells ?? []) out.set(sp.level, [...(out.get(sp.level) ?? []), sp]);
    return [...out.entries()].sort((a, b) => a[0] - b[0]);
  });
  const levelName = (n: number) => (n === 0 ? "Cantrips" : `Level ${n}`);
  const prepares = (cls: string) => d?.spell_limits?.[cls]?.kind === "prepared";

  let spellQuery = $state("");
  let spellClass = $state("");
  // where a new spell comes from (review S1): only class spells count against the limits
  let spellSource = $state<"class" | "subclass" | "race" | "item" | "other">("class");
  const SOURCES = { class: "class list", subclass: "subclass (always prepared)", race: "race", item: "an item", other: "other" };
  let spellHits = $state<any[]>([]);
  let searchSeq = 0;
  async function searchSpells() {
    const mine = ++searchSeq;
    const source = casters.length ? spellSource : "race";
    const cls = spellClass || casters[0];
    const q = encodeURIComponent(spellQuery.trim());
    // the class's own list up to the level it learns, filtered on the server before the limit (review S13)
    // the class's list (or a subclass's `spell_list`); a pack class with no list searches every list (review K4)
    const lim = d.spell_limits[cls];
    const filter = source === "class" ? `${lim?.any_list ? "" : `&class=${lim?.list ?? cls}`}&level_max=${lim?.max_level ?? 9}` : "";
    const got = await api("GET", `/api/campaigns/${campaign}/compendium?kind=spell&shared=true&limit=40${filter}&q=${q}`);
    if (mine === searchSeq) spellHits = got;
  }
  function addSpell(slug: string, level: number) {
    const source = casters.length ? spellSource : "race";
    const cls = spellClass || casters[0];
    const lim = d.spell_limits[cls];
    // a cleric, druid or paladin adds a spell to prepare it; a wizard's goes in the spellbook
    const prep = source === "class" && level > 0 && lim?.kind === "prepared" && cls !== "wizard" && lim.count < lim.max;
    const own = source === "race" || source === "item" || source === "other";
    save((sh) => sh.spells.push({ slug, prepared: prep, ...(own ? {} : { cls }), source }));
  }
  const onSheet = (slug: string) => (s?.spells ?? []).some((x: any) => x.slug === slug);

  // the spell card, opened from the list
  let cardDlg: HTMLDialogElement | undefined = $state();
  let card = $state<any>(null);
  async function openCard(slug: string) {
    card = (await api("GET", `/api/campaigns/${campaign}/compendium/spell/${slug}`)).data;
    queueMicrotask(() => cardDlg?.showModal());
  }

  // casting: a cantrip goes at once; a levelled spell picks its slot in a dialog
  let castDlg: HTMLDialogElement | undefined = $state();
  let castFor = $state<any>(null);
  let castPick = $state("");                   // "3" for a level 3 slot, "pact", or "ritual"
  let castError = $state("");
  let casting = $state(false);
  const slotOptions = $derived.by(() => {
    if (!castFor || !d) return [];
    const out: { key: string; text: string }[] = [];
    d.slots.forEach((mx: number, i: number) => {
      const free = mx - (s.slots_used[i] ?? 0);
      if (i + 1 >= castFor.level && free > 0) out.push({ key: String(i + 1), text: `Level ${i + 1} slot (${free} free)` });
    });
    if (["race", "item", "other"].includes(castFor.source))
      out.unshift({ key: "free", text: `Without a slot (its ${castFor.source} use)` });
    const pfree = d.pact.slots - s.pact_used;
    if (d.pact.slots && d.pact.level >= castFor.level && pfree > 0)
      out.push({ key: "pact", text: `Pact slot, level ${d.pact.level} (${pfree} free)` });
    return out;
  });
  // targets (T6.70): tokens on the caster's scene that they can see, up to the spell's count for the slot
  let aimTokens = $state<{ id: number; name: string; hidden?: boolean }[]>([]);
  let aim = $state<Record<number, number>>({});                // token id -> times picked (beams and darts repeat)
  let grows = $state("");                                      // the damage a higher slot raises, by choice (review R18)
  let castOther = $state(false);                                // Mage Armor for a friend
  const aimsAt = (sp: any) => !!sp.aims;
  const castLevel = $derived(!castFor ? 0 : castPick === "pact" ? d.pact.level
    : /^\d+$/.test(castPick) ? Number(castPick) : castFor.level);
  const aimMax = $derived(castFor ? Number(castFor.targets?.[String(castLevel)] ?? castFor.targets?.[String(castFor.level)] ?? 1) : 0);
  const aimCount = $derived(Object.values(aim).reduce((a, b) => a + b, 0));
  const aimList = () => Object.entries(aim).flatMap(([t, n]) => Array(n).fill(Number(t)));
  async function loadAim() {
    try {
      aimTokens = await api("GET", `/api/campaigns/${campaign}/characters/${id}/targets`);     // on the caster's scene (review R7)
    } catch { aimTokens = []; }
  }
  async function startCast(sp: any) {
    castError = "";
    aim = {}; castOther = false;
    grows = sp.grows?.[0] ?? "";
    if (sp.level === 0) {
      if (aimsAt(sp)) await loadAim(); else aimTokens = [];
      if (!aimTokens.length) { doCast(sp, {}); return; }
    } else if (aimsAt(sp)) await loadAim(); else aimTokens = [];
    castFor = sp;
    queueMicrotask(() => {
      castPick = sp.level === 0 ? "cantrip" : slotOptions[0]?.key ?? (sp.ritual_ok ? "ritual" : "");
      castDlg?.showModal();
    });
  }
  async function doCast(sp: any, how: Record<string, unknown>) {
    if (!cast || casting) return;
    casting = true;
    castError = "";
    const d20 = !!sp.attack && !how.ritual;
    const targets = castFor ? aimList() : [];
    const why = await cast({ char: id, spell: sp.slug, ...how, ...(targets.length ? { targets } : {}),
                             ...(castFor?.grows && castLevel > sp.level ? { grows } : {}), ...(castFor && castOther ? { other: true } : {}) }, d20,
                           d20 ? (am?.mode ?? undefined) : undefined);
    casting = false;
    if (why) { castError = why; if (!castFor) error = why; return; }
    castFor = null;
    castDlg?.close();
    queue = queue.then(() => load(id));
  }
  const castHow = (pick: string) => pick === "ritual" ? { ritual: true } : pick === "pact" ? { pact: true }
    : pick === "free" || pick === "cantrip" ? {} : { level: Number(pick) };

  // --- the player's own resources, and weapons ------------------------------------------------------------
  let resName = $state("");
  let resMax = $state(1);
  let resReset = $state("long");
  let weaponOptions = $state<{ slug: string; name: string }[]>([]);
  let weaponPick = $state("");
  async function loadWeapons() {
    if (!weaponOptions.length) weaponOptions = await api("GET", `/api/campaigns/${campaign}/compendium?kind=equipment&category=weapon&shared=true&limit=200`);
  }
  let layAmount = $state(5);

  // Level-up: preview from the server, then apply with the sheet's version.
  let lvlClass = $state("");
  let preview = $state<any>(null);
  let subclass = $state("");
  let classOptions = $state<{ slug: string; name: string }[]>([]);
  async function startLevel() {
    classOptions = await api("GET", `/api/campaigns/${campaign}/compendium?kind=class&shared=true&limit=50`);
    lvlClass = s.classes[0].cls;
    await previewLevel();
  }
  // the level's choices (T6.23, T6.25): an increase or a feat, the named picks, new spells
  let asiKind = $state<"" | "plus2" | "plus1" | "feat">("");
  let asiA = $state("");
  let asiB = $state("");
  let featPick = $state("");
  let featAbility = $state("");
  let picks = $state<Record<string, string[]>>({});
  let spellPicks = $state<string[]>([]);
  let spellList = $state<{ slug: string; name: string; level: number }[]>([]);
  const ABIL_NAME: Record<string, string> = { str: "Strength", dex: "Dexterity", con: "Constitution", int: "Intelligence", wis: "Wisdom", cha: "Charisma" };
  const featOf = (slug: string) => preview?.feats?.find((f: any) => f.slug === slug);
  const featChooses = (slug: string) => featOf(slug)?.increase?.from as string[] | undefined;
  function resetPicks() { asiKind = ""; asiA = ""; asiB = ""; featPick = ""; featAbility = ""; picks = {}; spellPicks = []; }
  // a newer preview (a subclass picked while the first loads) wins, and picks made meanwhile are kept: the
  // reply used to reset them, so a choice made before it landed was lost (the packs flow failed half the time)
  let previewSeq = 0;
  async function previewLevel() {
    error = "";
    const sub = subclass ? `&subclass=${encodeURIComponent(subclass)}` : "";
    const seq = ++previewSeq;
    try {
      const got = await api("GET", `/api/campaigns/${campaign}/characters/${id}/level-up?cls=${lvlClass}${sub}`);
      if (seq !== previewSeq) return;
      preview = got;
      const before = picks;
      picks = Object.fromEntries((preview.choices ?? []).map((ch: any) => [ch.feature, Array.from({ length: ch.count }, (_, i) => {
        const v = before[ch.feature]?.[i] ?? "";
        return (ch.options ?? []).some((o: any) => o.slug === v) ? v : "";
      })]));
      const sp = preview.spells;
      const n = sp ? sp.new_spells + sp.new_cantrips : 0;
      spellPicks = Array(n).fill("");
      // a level at a time: with the books imported a wizard's whole list is past the 200 a search returns (T7.18)
      const list = n ? (await Promise.all(Array.from({ length: sp.max_level + 1 }, (_, l) => api("GET",
        `/api/campaigns/${campaign}/compendium?kind=spell&class=${sp.cls}&level=${l}&shared=true&limit=200`)))).flat() : [];
      if (seq === previewSeq) spellList = list;
    } catch (err) { if (seq === previewSeq) { preview = null; error = (err as Error).message; } }
  }
  function advanceBody() {
    if (!preview?.asi || !asiKind) return null;
    if (asiKind === "plus2") return asiA ? { abilities: { [asiA]: 2 } } : null;
    if (asiKind === "plus1") return asiA && asiB && asiA !== asiB ? { abilities: { [asiA]: 1, [asiB]: 1 } } : null;
    if (!featPick) return null;
    return { feat: featPick, abilities: featChooses(featPick) && featAbility ? { [featAbility]: featOf(featPick).increase.amount ?? 1 } : {} };
  }
  async function applyLevel() {
    error = "";
    const choices = Object.entries(picks).flatMap(([feature, xs]) => xs.filter(Boolean).map((choice) => ({ feature, choice })));
    try {
      c = await api("POST", `/api/campaigns/${campaign}/characters/${id}/level-up`,
                    { cls: lvlClass, version: c.version, subclass: subclass || null, advance: advanceBody(),
                      choices, spells: spellPicks.filter(Boolean) });
      preview = null;
      subclass = "";
      resetPicks();
      onChanged?.();
    } catch (err) { error = (err as Error).message; }
  }
  // an improvement a level left owed (review K1): filled later through its own route, checked as at level-up
  let owedKind = $state<"" | "plus2" | "plus1" | "feat">("");
  let owedA = $state("");
  let owedB = $state("");
  let owedFeat = $state("");
  let owedFeatAbility = $state("");
  let owedFeatFrom = $state<string[] | null>(null);
  let owedAmount = $state(1);
  let featList = $state<{ slug: string; name: string }[]>([]);
  async function loadFeats() {
    if (!featList.length) featList = await api("GET", `/api/campaigns/${campaign}/compendium?kind=feat&shared=true&limit=200`);
  }
  async function pickOwedFeat() {
    owedFeatAbility = ""; owedFeatFrom = null;
    if (!owedFeat) return;
    const f = await api("GET", `/api/campaigns/${campaign}/compendium/feat/${owedFeat}`);
    const inc = f.data.ability_increase;
    if (inc && Array.isArray(inc.from)) { owedFeatFrom = inc.from; owedAmount = inc.amount ?? 1; }
  }
  function fillOwed(o: { cls: string; level: number }) {
    const body: any = { cls: o.cls, level: o.level, abilities: {} };
    if (owedKind === "plus2" && owedA) body.abilities = { [owedA]: 2 };
    else if (owedKind === "plus1" && owedA && owedB) body.abilities = { [owedA]: 1, [owedB]: 1 };
    else if (owedKind === "feat" && owedFeat) { body.feat = owedFeat; if (owedFeatAbility) body.abilities = { [owedFeatAbility]: owedAmount }; }
    act("/advances", body).then(() => { if (!error) { owedKind = ""; owedA = ""; owedB = ""; owedFeat = ""; } });
  }
  async function exportFile() {
    try {
      const got = await api("GET", `/api/campaigns/${campaign}/characters/${id}/export`);
      const url = URL.createObjectURL(new Blob([JSON.stringify(got, null, 2)], { type: "application/json" }));
      const a = document.createElement("a");
      a.href = url;
      a.download = `${String(got.sheet.name).replace(/[^\p{L}\p{N} _-]+/gu, "").trim() || "character"}.json`;
      a.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (err) { error = (err as Error).message; }
  }
  // tools and languages the player picked (beyond race and background)
  let newLang = $state("");
  let newTool = $state("");
  const sourceLine = (a: string) => (d?.ability_sources ?? []).filter((x: any) => x.ability === a)
    .map((x: any) => `+${x.amount} ${x.from}`).join(", ");
  const pips = (n: number, used: number) => Array.from({ length: n }, (_, i) => i < n - used);
</script>

{#if c}
  <article class="sheet" data-testid="sheet">
    <!-- a refusal shows at the top of the screen wherever the control was, a phone included (review S4) -->
    {#if error}
      <div class="alert" role="alert" data-testid="sheet-error">
        <span>{error}</span><button class="small ghost" aria-label="Dismiss" onclick={() => (error = "")}>×</button>
      </div>
    {/if}
    <header class="row head">
      <h3>{s.name}</h3><span class="muted">{d.class_line} · {d.race_name ?? s.race}</span>
      <span class="grow"></span>
      <button class="small quiet" onclick={exportFile} title="Save this character as a file, to keep or to take to another table" data-testid="sheet-export">Export</button>
      <span class="insp" data-testid="insp">
        {#if s.inspiration}
          <span class="chip good" data-testid="insp-state">Inspired</span>
          <button class="small" onclick={() => act("/inspiration", { action: "spend" })} data-testid="insp-spend">Spend inspiration</button>
        {:else}
          <span class="muted small-text" data-testid="insp-state">No inspiration</span>
          {#if isGm}<button class="small" onclick={() => act("/inspiration", { action: "grant" })} data-testid="insp-grant">Grant inspiration</button>{/if}
        {/if}
      </span>
    </header>
    <div class="top row">
      <div class="stat" data-testid="sheet-ac"><span>AC</span><b>{d.ac}</b></div>
      <button class="stat" onclick={() => r(`d20${signed(d.initiative)}`, "initiative", "initiative", im)} data-testid="sheet-init">
        <span>Init</span><b>{signed(d.initiative)}</b>{#if im?.why}<span class="why" title={modeWord(im)}>{modeShort(im)}</span>{/if}</button>
      <div class="stat"><span>Speed</span><b>{d.speed}</b></div>
      <div class="stat"><span>Prof</span><b>{signed(d.pb)}</b></div>
      <div class="stat hp">
        <span>HP</span>
        <div class="row">
          <input type="number" value={s.hp.current} aria-label="Current hit points" data-testid="sheet-hp"
                 onchange={(e) => save((sh) => (sh.hp.current = Number((e.target as HTMLInputElement).value)))} />
          <span>/ {d.max_hp}</span>
        </div>
        <label class="muted">temp <input type="number" min="0" value={s.hp.temp}
          onchange={(e) => save((sh) => (sh.hp.temp = Number((e.target as HTMLInputElement).value)))} /></label>
      </div>
      {#if s.concentration}<span class="chip" data-testid="sheet-conc">concentrating: {s.concentration}</span>{/if}
    </div>
    {#if s.conditions.length || s.exhaustion}
      <p class="modes" data-testid="sheet-modes">
        {#each s.conditions as cond}<span class="chip bad">{cond}</span>{/each}
        {#if s.exhaustion}<span class="chip bad">exhaustion {s.exhaustion}</span>{/if}
        {#if am?.why}<span class="small-text">Attacks: {modeWord(am)}.</span>{/if}
        {#if cm?.why}<span class="small-text">Checks: {modeWord(cm)}.</span>{/if}
      </p>
    {/if}

    <!-- what's counted in the numbers above that isn't typed on the sheet (T7.2-T7.4) -->
    {#if d.changes?.length || s.mage_armor || onSheet("mage-armor")}
      <div class="changes small-text" data-testid="sheet-changes">
        {#if s.mage_armor || onSheet("mage-armor")}
          <label><input type="checkbox" checked={!!s.mage_armor} disabled={!!s.armor} data-testid="mage-armor"
            onchange={(e) => tick(e, (on) => (sh) => (sh.mage_armor = on))} /> Mage Armor{s.armor ? " (not in armour)" : ""}</label>
        {/if}
        {#if d.changes?.length}<span class="muted">Counted:</span>{/if}
        {#each d.changes ?? [] as x}<span class="chip" title={`From ${x.from}`}>{x.text} <span class="muted">{x.from}</span></span>{/each}
      </div>
    {/if}

    <!-- what a turn uses: attacks, resources, spells (T6.17-T6.19) -->
    <div class="play">
      <section aria-labelledby="h-attacks">
        <h4 id="h-attacks">Attacks</h4>
        {#each d.attacks as a}
          <div class="line atk">
            <span class="name">{a.name}</span>
            <button class="small" onclick={() => rollWith("attack", `d20${signed(a.to_hit)}`, `${s.name}: ${a.name} attack`,
                                                          (e, l) => roll(e, l, "attack", undefined, withMode(am, { damage: [{ expr: a.damage, ...typed(a) }] }) as any))}
                    aria-label={`${a.name} attack ${signed(a.to_hit)}${am?.why ? `, ${modeShort(am)}` : ""}`}
                    data-testid={`atk-${a.slug}`}>{signed(a.to_hit)}{#if am?.why}<span class="why" title={modeWord(am)}>{modeShort(am)}</span>{/if}</button>
            <button class="small ghost" onclick={() => rollWith("damage", a.damage, `${s.name}: ${a.name} damage`,
                                                                (e, l) => roll(e, l, "damage", undefined, typed(a)))} data-testid={`dmg-${a.slug}`}>{a.damage} {a.damage_type}</button>
            {#if d.versatile?.[a.slug]}
              <button class="small ghost" title="Two-handed (versatile)" onclick={() => rollWith("damage", d.versatile[a.slug], `${s.name}: ${a.name} damage (two hands)`,
                                                                                                   (e, l) => roll(e, l, "damage", undefined, typed(a)))}
                      data-testid={`atk-vers-${a.slug}`}>{d.versatile[a.slug]} two hands</button>
            {/if}
            {#if a.offhand}
              <button class="small ghost" title="The off-hand attack's damage, a bonus action" onclick={() => rollWith("damage", a.offhand, `${s.name}: ${a.name} damage (off hand)`,
                                                                                                         (e, l) => roll(e, l, "damage", undefined, typed(a)))}
                      data-testid={`atk-off-${a.slug}`}>{a.offhand} off hand</button>
            {/if}
            {#if a.notes?.length}<span class="notes small-text" data-testid={`atk-notes-${a.slug}`}>{a.notes.join("; ")}</span>{/if}
          </div>
        {/each}
        {#if d.maneuvers?.length}
          <!-- maneuvers (T6.74): pick one for the next attack or damage roll, or use one whose die stands alone -->
          <div class="maneuvers" data-testid="sheet-maneuvers">
            <h5 class="sub">Maneuvers</h5>
            {#each d.maneuvers as m (m.slug)}
              <div class="line" data-testid={`man-${m.slug}`}>
                <span class="name" title={m.text}>{m.name}</span>
                <span class="muted small-text">{m.die ?? ""} {m.adds === "attack" ? "on an attack roll" : m.adds === "damage" ? "on a damage roll" : "on its own"}</span>
                {#if m.adds === "roll"}
                  <button class="small ghost" disabled={!m.left || spending} onclick={() => maneuverAlone(m)} data-testid={`man-use-${m.slug}`}>Use</button>
                {:else}
                  <button class="small ghost" class:armed={armed === m.slug} aria-pressed={armed === m.slug} disabled={spending || (!m.left && armed !== m.slug)}
                          onclick={() => (armed = armed === m.slug ? "" : m.slug)} data-testid={`man-arm-${m.slug}`}>{armed === m.slug ? "Ready" : "Add"}</button>
                {/if}
              </div>
            {/each}
            <p class="muted small-text" data-testid="man-left">{d.maneuvers[0].resource_name}: {d.maneuvers[0].left} left{armedM ? `. ${armedM.name} goes on the next ${armedM.adds} roll made from this sheet, not on the log's Damage button` : ""}</p>
          </div>
        {/if}
        {#if d.reactions?.length}
          <div class="reactions" data-testid="sheet-reactions">
            <h5 class="sub">Reactions</h5>
            {#each d.reactions as rx}
              <p class="small-text" class:muted={!rx.ready}><b>{rx.name}.</b> {rx.text}{#if !rx.ready} <span class="chip">needs {rx.needs}</span>{/if}</p>
            {/each}
          </div>
        {/if}
        <details class="add" ontoggle={(e) => (e.target as HTMLDetailsElement).open && loadWeapons()}>
          <summary class="small-text">Add or remove a weapon</summary>
          {#each s.weapons as w, i}
            <div class="line"><span>{d.attacks.find((a: any) => a.slug === w.slug)?.name ?? w.slug}</span>
              <button class="small ghost" onclick={() => save((sh) => sh.weapons.splice(i, 1))}>remove</button></div>
          {/each}
          <div class="row">
            <select bind:value={weaponPick} aria-label="Weapon to add" data-testid="weapon-pick">
              <option value="">choose a weapon</option>
              {#each weaponOptions as w}<option value={w.slug}>{w.name}</option>{/each}
            </select>
            <button class="small" disabled={!weaponPick} data-testid="weapon-add"
                    onclick={() => { const slug = weaponPick; weaponPick = ""; save((sh) => sh.weapons.push({ slug, proficient: true, magic: 0 })); }}>Add</button>
          </div>
        </details>
        <!-- saved rolls (T6.43): Sneak Attack, a guidance-boosted check, anything typed more than once -->
        <h5 class="sub" id="h-macros">Saved rolls</h5>
        <Macros macros={s.macros ?? []} {roll} prefix={s.name} tid="sheet-macro"
                save={(next) => save((sh) => (sh.macros = next))} />
      </section>

      <section aria-labelledby="h-res" data-testid="sheet-resources">
        <h4 id="h-res">Resources</h4>
        {#each d.class_resources as res (res.id)}
          <div class="line res" data-testid={`res-${res.id}`}>
            <span class="name">{res.name}{res.die ? ` (${res.die})` : ""}</span>
            {#if res.max === null}
              <span class="muted small-text">unlimited</span>
            {:else if res.max <= 6}
              <span class="pips" aria-hidden="true">{#each pips(res.max, res.used) as on}<span class="pip" class:on></span>{/each}</span>
            {/if}
            {#if res.max !== null}<span class="count" data-testid={`res-left-${res.id}`}>{res.left} of {res.max}{res.unit ? ` ${res.unit}` : ""} left</span>{/if}
            <span class="muted small-text">{res.refill === "short" ? "short rest" : res.refill === "long" ? "long rest" : "long rest, part on a short"}</span>
            {#if res.id === "lay-on-hands"}
              <input type="number" min="1" max={res.left || 1} bind:value={layAmount} aria-label="Hit points to spend" class="amt" />
            {/if}
            <button class="small" disabled={res.max !== null && !res.left}
                    onclick={() => act(`/resources/${res.id}`, { action: "spend", amount: res.id === "lay-on-hands" ? Number(layAmount) || 1 : 1 })}
                    aria-label={`Use ${res.name}`} data-testid={`res-use-${res.id}`}>Use</button>
            {#if res.max !== null}
              <button class="small ghost" disabled={!res.used} onclick={() => act(`/resources/${res.id}`, { action: "restore" })}
                      aria-label={`Get one ${res.name} back`} data-testid={`res-back-${res.id}`}>+1</button>
            {/if}
            {#if res.detail}<span class="muted small-text detail">{res.detail}</span>{/if}
          </div>
        {/each}
        {#each s.resources as res, i}
          <div class="line res" data-testid="myres">
            <span class="name">{res.name}</span>
            <span class="count">{res.max - res.used} of {res.max} left</span>
            <span class="muted small-text">{res.reset === "none" ? "no refill" : `${res.reset} rest`}</span>
            <button class="small" disabled={res.used >= res.max} aria-label={`Use ${res.name}`} onclick={() => save((sh) => (sh.resources[i].used += 1))}>Use</button>
            <button class="small ghost" disabled={!res.used} aria-label={`Get one ${res.name} back`} onclick={() => save((sh) => (sh.resources[i].used -= 1))}>+1</button>
            <button class="small ghost" aria-label={`Remove ${res.name}`} onclick={() => save((sh) => sh.resources.splice(i, 1))}>×</button>
          </div>
        {/each}
        {#if !d.class_resources.length && !s.resources.length}<p class="muted small-text">No class resources at this level.</p>{/if}
        <details class="add">
          <summary class="small-text">Track something else</summary>
          <form class="row" onsubmit={(e) => { e.preventDefault(); if (!resName.trim()) return; const n = resName.trim(), mx = Number(resMax) || 1, rs = resReset;
                                             resName = ""; save((sh) => sh.resources.push({ name: n, max: mx, used: 0, reset: rs })); }}>
            <label class="field">Name <input bind:value={resName} /></label>
            <label class="field">Uses <input type="number" min="1" max="99" bind:value={resMax} class="amt" /></label>
            <label class="field">Refill <select bind:value={resReset}><option value="long">long rest</option>
              <option value="short">short rest</option><option value="none">none</option></select></label>
            <button class="small">Add</button>
          </form>
        </details>
      </section>
    </div>

    {#if casters.length || d.spells.length}
      <section class="spells" aria-labelledby="h-spells" data-testid="sheet-spells">
        <h4 id="h-spells">Spells</h4>
        {#each casters as cls}
          {@const lim = d.spell_limits[cls]}
          {@const sc = d.spellcasting[cls]}
          <div class="line" data-testid={`spell-limit-${cls}`}>
            <b class="cap">{cls}</b>
            {#if sc}<span>DC {sc.save_dc}</span>
              <button class="small" onclick={() => r(`d20${signed(sc.attack)}`, "spell attack", "attack", am)}>attack {signed(sc.attack)}{#if am?.why}<span class="why" title={modeWord(am)}>{modeShort(am)}</span>{/if}</button>{/if}
            <span class="small-text" title={lim.why}>{lim.kind === "prepared" ? "prepared" : "known"} {lim.count}{lim.max !== null ? ` of ${lim.max}` : ""}</span>
            {#if lim.cantrips_max}<span class="small-text">cantrips {lim.cantrips} of {lim.cantrips_max}</span>{/if}
            {#if lim.why}<span class="muted small-text">({lim.why})</span>{/if}
            {#if lim.note}<span class="muted small-text" data-testid={`spell-note-${cls}`}>{lim.note}</span>{/if}
          </div>
        {/each}
        {#if d.slots.length || d.pact.slots}
          <div class="row slots" data-testid="sheet-slots">
            {#each d.slots as mx, i}
              <span class="slot" data-testid={`slots-${i + 1}`} aria-label={`Level ${i + 1} slots: ${mx - (s.slots_used[i] ?? 0)} of ${mx} free`}>
                <span class="small-text">L{i + 1}</span>
                {#each pips(mx, s.slots_used[i] ?? 0) as on}<span class="pip" class:on></span>{/each}
                <span class="visually-hidden">{mx - (s.slots_used[i] ?? 0)} of {mx} free</span>
              </span>
            {/each}
            {#if d.pact.slots}
              <span class="slot" data-testid="slots-pact" aria-label={`Pact slots, level ${d.pact.level}: ${d.pact.slots - s.pact_used} of ${d.pact.slots} free`}>
                <span class="small-text">Pact L{d.pact.level}</span>
                {#each pips(d.pact.slots, s.pact_used) as on}<span class="pip on-pact" class:on></span>{/each}
                <span class="visually-hidden">{d.pact.slots - s.pact_used} of {d.pact.slots} free</span>
              </span>
            {/if}
          </div>
        {/if}
        {#each byLevel as [lvl, rows]}
          <details class="lvl" open={lvl > 0 || rows.length <= 6}>
            <summary>{levelName(lvl)} <span class="muted small-text">({rows.length})</span></summary>
            {#each rows as sp (sp.slug + sp.cls)}
              <div class="spell" data-testid="spell-row" data-slug={sp.slug}>
                <span class="sname">
                <button class="ghost link" onclick={() => openCard(sp.slug)} data-testid={`spell-open-${sp.slug}`}>{sp.name}</button>
                {#if sp.ritual}<span class="tag" title="ritual">R</span>{/if}
                {#if sp.concentration}<span class="tag" title="concentration">C</span>{/if}
                {#if casters.length > 1 && sp.cls}<span class="muted small-text">{sp.cls}</span>{/if}
                {#if sp.source === "subclass"}<span class="tag" data-testid={`spell-source-${sp.slug}`}>always prepared</span>
                {:else if sp.source !== "class"}<span class="tag" data-testid={`spell-source-${sp.slug}`}>{sp.source}{sp.dc_value ? `, DC ${sp.dc_value}` : ""}</span>{/if}
                </span>
                {#if sp.level > 0 && prepares(sp.cls) && sp.source === "class"}
                  <label class="small-text prep"><input type="checkbox" checked={sp.prepared} data-testid={`spell-prep-${sp.slug}`} aria-label={`Prepare ${sp.name}`}
                    onchange={(e) => tick(e, (on) => (sh) => { const x = sh.spells.find((y: any) => y.slug === sp.slug && (y.cls ?? sp.cls) === sp.cls); if (x) x.prepared = on; })} /> <span class="prep-word">prepared</span></label>
                {:else}<span></span>{/if}
                {#if cast}
                  <button class="small cast" disabled={!sp.castable || casting} title={sp.why || "Cast"} onclick={() => startCast(sp)}
                          aria-label={`Cast ${sp.name}${sp.attack && am?.why ? `, ${modeShort(am)}` : ""}`}
                          data-testid={`spell-cast-${sp.slug}`}>Cast{#if sp.attack && am?.why}<span class="why" title={modeWord(am)}>{modeShort(am)}</span>{/if}</button>
                {/if}
                <button class="small ghost" aria-label={`Remove ${sp.name}`} onclick={async () => {
                  if (!(await ask({ title: `Remove ${sp.name} from the sheet?`, ok: "Remove", danger: true }))) return;
                  save((sh) => { const i = sh.spells.findIndex((y: any) => y.slug === sp.slug && (y.cls ?? sp.cls) === sp.cls);
                                 if (i >= 0) sh.spells.splice(i, 1); }); }}>×</button>
                {#if sp.why}<span class="muted small-text why-line" data-testid={`spell-why-${sp.slug}`}>{sp.why}</span>{/if}
              </div>
            {/each}
          </details>
        {/each}
        {#if !d.spells.length}<p class="muted small-text">No spells yet. Add them below.</p>{/if}
        <details class="add" data-testid="spell-add">
          <summary class="small-text">Add spells</summary>
          {@render addForm()}
        </details>
      </section>
    {:else}
      <details class="fold add" data-testid="spell-add">
        <summary><b>Spells</b> <span class="muted">from a race or an item</span></summary>
        {@render addForm()}
      </details>
    {/if}

    {#snippet addForm()}
          <form class="row" onsubmit={(e) => { e.preventDefault(); searchSpells(); }}>
            {#if casters.length}
              <select bind:value={spellSource} aria-label="Where the spell comes from" data-testid="spell-source" onchange={searchSpells}>
                {#each Object.entries(SOURCES) as [k, v]}<option value={k}>{v}</option>{/each}</select>
            {/if}
            {#if casters.length > 1}
              <select bind:value={spellClass} aria-label="Class list" onchange={searchSpells}>
                {#each casters as cls}<option value={cls}>{cls}</option>{/each}</select>
            {/if}
            <input bind:value={spellQuery} placeholder="Spell name" aria-label="Find a spell" data-testid="spell-search" />
            <button class="small" data-testid="spell-find">Find</button>
          </form>
          {#each spellHits as h (h.slug)}
            <div class="line" data-testid="spell-hit">
              <span>{h.name}</span><span class="muted small-text">{h.level ? `level ${h.level}` : "cantrip"}</span>
              <button class="small" disabled={onSheet(h.slug)} onclick={() => addSpell(h.slug, h.level ?? 0)}
                      aria-label={onSheet(h.slug) ? `${h.name} is on the sheet` : `Add ${h.name}`}
                      data-testid={`spell-add-${h.slug}`}>{onSheet(h.slug) ? "On the sheet" : "Add"}</button>
            </div>
          {/each}
    {/snippet}

    <div class="grid">
      <section>
        <h4>Abilities</h4>
        {#each ABIL as a}
          {@const sm = d.roll_modes?.saves?.[a]}
          <div class="line">
            <button class="ghost" onclick={() => r(`d20${signed(d.mods[a])}`, `${a.toUpperCase()} check`, "check", cm)}>
              {a.toUpperCase()} <span title={sourceLine(a) ? `${s.abilities[a]} base, ${sourceLine(a)}` : undefined} data-testid={`score-${a}`}>{d.abilities?.[a] ?? s.abilities[a]}{#if sourceLine(a)}<sup aria-hidden="true">↑</sup><span class="visually-hidden">, raised: {sourceLine(a)}</span>{/if}</span> ({signed(d.mods[a])}){#if cm?.why}<span class="why" title={modeWord(cm)}>{modeShort(cm)}</span>{/if}</button>
            <!-- a Str or Dex save while paralyzed, petrified, stunned or unconscious fails with no roll (review M14) -->
            <button class="ghost small" onclick={() => r(`d20${signed(d.saves[a])}`, `${a.toUpperCase()} save`, "save", sm)}
                    disabled={sm?.auto === "fail"} title={sm?.auto === "fail" ? modeWord(sm) : undefined}
                    data-testid={`save-${a}`}>save {signed(d.saves[a])}{(d.save_prof ?? s.saves).includes(a) ? " ●" : ""}{#if sm?.why}<span class="why" title={modeWord(sm)}>{modeShort(sm)}</span>{/if}</button>
          </div>
        {/each}
        <p class="muted">Passive Perception {d.passive_perception}</p>
        {#if isGm}
          <!-- review K5: the server converts the stored scores so the numbers don't move -->
          <label class="small-text" title="On: the stored scores are base scores and the race's bonuses are added; switching converts them">
            <input type="checkbox" checked={!!s.base_abilities} data-testid="base-abilities"
              onchange={(e) => save((sh) => (sh.base_abilities = (e.target as HTMLInputElement).checked))} /> base scores (race adds its bonuses)</label>
        {/if}
      </section>
      <section>
        <h4>Skills</h4>
        {#each Object.entries(d.skills) as [k, v]}
          <button class="ghost skill" onclick={() => r(`d20${signed(v as number)}`, skillName(k), "check", cm)} data-testid={`skill-${k}`}>
            <span>{skillName(k)}{(d.skill_prof ? d.skill_prof[k] : s.skills[k] && s.skills[k] !== "none") ? (d.skill_prof?.[k] === "expertise" ? " ●●" : " ●") : ""}</span>
            {#if cm?.why}<span class="why inline" title={modeWord(cm)}>{modeShort(cm)}</span>{/if}<span>{signed(v as number)}</span>
          </button>
        {/each}
      </section>
      <section>
        <h4>Hit dice</h4>
        {#each Object.entries(d.hit_dice_max) as [die, max]}
          <div class="line"><span>{die}: {(max as number) - (s.hit_dice_used[die] ?? 0)} of {max}</span>
            <button class="small" onclick={() => r(`1${die}${signed(d.mods.con)}`, "hit die")}>roll</button></div>
        {/each}
        <h4>Death saves</h4>
        <!-- rolled from the initiative tracker, which keeps the count (T3.15) -->
        <div class="line" data-testid="sheet-death"><span>✓ {s.death_saves.success} ✗ {s.death_saves.failure}
          {#if s.death_saves.dead}<b>dead</b>{:else if s.death_saves.stable}stable{/if}</span></div>
        {#if s.hp.current === 0 && !s.death_saves.stable && !s.death_saves.dead}
          <Stabilise {campaign} char={id} {isGm} {me} tries={s.death_saves.tries ?? 0} changed={() => { queue = queue.then(() => load(id)).catch(() => {}); }} />
        {/if}
      </section>
    </div>

    <section>
      <h4>Conditions</h4>
      <div class="conds">
        {#each CONDS as cond}
          <label><input type="checkbox" checked={s.conditions.includes(cond)} data-testid={`cond-${cond}`}
            onchange={(e) => save((sh) => { const on = (e.target as HTMLInputElement).checked;
              sh.conditions = on ? [...sh.conditions, cond] : sh.conditions.filter((x: string) => x !== cond); })} /> {cond}</label>
        {/each}
        <label>exhaustion <input type="number" min="0" max="6" value={s.exhaustion}
          onchange={(e) => save((sh) => (sh.exhaustion = Number((e.target as HTMLInputElement).value)))} /></label>
      </div>
    </section>

    <!-- by type (T3.11): applied damage is halved, ignored or doubled to match; one line until opened (T6.20) -->
    <details class="fold" open={!!defenceLine(s)}>
      <summary><b>Resistances and immunities</b> <span class="muted" data-testid="def-line">{defenceLine(s) || "none"}</span></summary>
      <div class="conds" data-testid="sheet-defences">
        {#each DAMAGE_TYPES as t}
          <label>{t} <select value={defence(s, t)} data-testid={`def-${t}`}
            onchange={(e) => save((sh) => setDefence(sh, t, (e.target as HTMLSelectElement).value))}>
            <option value="">normal</option><option value="resistances">resistant</option>
            <option value="immunities">immune</option><option value="vulnerabilities">vulnerable</option></select></label>
        {/each}
      </div>
    </details>

    <!-- what race, background and level-ups gave (T6.23-T6.25): the server works them out from the records -->
    <details class="fold" open data-testid="sheet-gains">
      <summary><b>Feats, proficiencies and languages</b>
        <span class="muted">{[d.size, ...(d.feats ?? []).map((f: any) => f.name)].filter(Boolean).join(" · ")}</span></summary>
      {#each d.owed ?? [] as o (o.cls + o.level)}
        <fieldset class="lvl-pick owed" data-testid={`owed-${o.cls}-${o.level}`}>
          <legend>{o.text} <span class="muted small-text">{o.cls} {o.level}</span></legend>
          <select bind:value={owedKind} aria-label="Increase or feat" data-testid="owed-kind" onchange={loadFeats}>
            <option value="">choose</option><option value="plus2">+2 to one ability</option>
            <option value="plus1">+1 to two abilities</option><option value="feat">a feat</option></select>
          {#if owedKind === "plus2" || owedKind === "plus1"}
            <select bind:value={owedA} aria-label="Ability to raise" data-testid="owed-a"><option value="">ability</option>
              {#each ABIL as a}<option value={a} disabled={d.own_abilities?.[a] >= 20}>{ABIL_NAME[a]} ({d.own_abilities?.[a]})</option>{/each}</select>
          {/if}
          {#if owedKind === "plus1"}
            <select bind:value={owedB} aria-label="Second ability to raise" data-testid="owed-b"><option value="">ability</option>
              {#each ABIL as a}<option value={a} disabled={a === owedA || d.own_abilities?.[a] >= 20}>{ABIL_NAME[a]} ({d.own_abilities?.[a]})</option>{/each}</select>
          {/if}
          {#if owedKind === "feat"}
            <select bind:value={owedFeat} aria-label="Feat" data-testid="owed-feat" onchange={pickOwedFeat}><option value="">choose a feat</option>
              {#each featList as f}<option value={f.slug}>{f.name}</option>{/each}</select>
            {#if owedFeatFrom}
              <select bind:value={owedFeatAbility} aria-label="Ability the feat raises" data-testid="owed-feat-ability"><option value="">ability</option>
                {#each owedFeatFrom as a}<option value={a}>{ABIL_NAME[a]}</option>{/each}</select>
            {/if}
          {/if}
          <button class="small" onclick={() => fillOwed(o)} data-testid="owed-take">Take it</button>
        </fieldset>
      {/each}
      <div class="gains">
        {#if d.feats?.length}
          <div data-testid="sheet-feats"><h5>Feats</h5>
            {#each d.feats as f (f.cls + f.level)}
              <details class="feature"><summary>{f.name} <span class="muted small-text">{f.cls} {f.level}</span></summary>
                {#each f.desc as para}<p class="small-text">{para}</p>{/each}</details>
            {/each}</div>
        {/if}
        {#if d.ability_sources?.length}
          <div data-testid="sheet-increases"><h5>Increases</h5>
            <ul class="plain">{#each d.ability_sources as x}<li class="small-text">{x.ability.toUpperCase()} +{x.amount} <span class="muted">{x.from}</span></li>{/each}</ul></div>
        {/if}
        {#if d.choices?.length}
          <div data-testid="sheet-choices"><h5>Choices</h5>
            <ul class="plain">{#each d.choices as ch}<li class="small-text">{ch.text} <span class="muted">{ch.cls} {ch.level}</span></li>{/each}</ul></div>
        {/if}
        {#if d.traits?.length}
          <div data-testid="sheet-traits"><h5>Traits</h5><p class="small-text">{d.traits.join(", ")}</p></div>
        {/if}
        <div data-testid="sheet-languages"><h5>Languages</h5>
          <p class="small-text">{(d.languages ?? []).join(", ") || "none listed"}</p>
          <form class="row" onsubmit={(e) => { e.preventDefault(); const v = newLang.trim(); if (v) { newLang = ""; save((sh) => (sh.languages = [...(sh.languages ?? []), v])); } }}>
            <input bind:value={newLang} placeholder="Add a language" aria-label="Add a language" data-testid="lang-new" />
            <button class="small" data-testid="lang-add">Add</button></form>
        </div>
        <div data-testid="sheet-tools"><h5>Tools</h5>
          <p class="small-text">{(d.tools ?? []).join(", ") || "none listed"}</p>
          <form class="row" onsubmit={(e) => { e.preventDefault(); const v = newTool.trim(); if (v) { newTool = ""; save((sh) => (sh.tools = [...(sh.tools ?? []), v])); } }}>
            <input bind:value={newTool} placeholder="Add a tool" aria-label="Add a tool proficiency" data-testid="tool-new" />
            <button class="small" data-testid="tool-add">Add</button></form>
        </div>
      </div>
    </details>

    <details class="fold" data-testid="sheet-features">
      <summary><b>Features</b> <span class="muted">({d.features.length})</span></summary>
      {#each d.features as f (f.cls + f.slug)}
        <details class="feature">
          <summary>{f.name} <span class="muted small-text">{f.source} {f.level}</span></summary>
          {#each f.desc as para}<p class="small-text">{para}</p>{/each}
        </details>
      {/each}
    </details>

    <Inventory {campaign} {s} {d} {save} {tick} {act} {roll} />

    <section>
      <h4>Level up</h4>
      {#if s.levels_granted}<p class="ready" data-testid="lvl-granted">The GM has granted {s.levels_granted === 1 ? "a level" : `${s.levels_granted} levels`}.</p>{/if}
      {#if s.xp}<p class="muted" data-testid="lvl-xp">{s.xp} XP</p>{/if}
      {#if !preview}
        <button class="small" onclick={startLevel} data-testid="lvl-start">Level up…</button>
      {:else}
        <div class="row">
          <select bind:value={lvlClass} aria-label="Class for the new level" onchange={() => { subclass = ""; resetPicks(); previewLevel(); }} data-testid="lvl-class">
            {#each classOptions as o}<option value={o.slug}>{o.name}</option>{/each}
          </select>
          <span>→ level {preview.new_level}, +{preview.hp_gain} HP{preview.pb_change ? `, proficiency +${preview.pb_change}` : ""}
            {preview.asi ? ", ability score improvement" : ""}</span>
        </div>
        {#if preview.advancement && !preview.advancement.ready}<p class="muted" data-testid="lvl-not-due">{preview.advancement.mode === "xp"
          ? `Not due yet: the next level needs ${preview.advancement.next_xp} XP.` : "The GM hasn't granted a level yet."}</p>{/if}
        {#if preview.features.length}<p class="muted">New: {preview.features.map((f: any) => f.name).join(", ")}</p>{/if}
        {#if preview.needs_subclass}
          <select bind:value={subclass} onchange={previewLevel} aria-label="Subclass" data-testid="lvl-subclass"><option value="">choose a subclass</option>
            {#each preview.subclass_options as o}<option value={o.slug}>{o.name}</option>{/each}</select>
        {/if}
        {#if preview.asi}
          <fieldset class="lvl-pick" data-testid="lvl-asi"><legend>Ability score improvement</legend>
            <select bind:value={asiKind} aria-label="Increase or feat" data-testid="lvl-asi-kind">
              <option value="">decide later (owed on the sheet)</option><option value="plus2">+2 to one ability</option>
              <option value="plus1">+1 to two abilities</option><option value="feat">a feat</option></select>
            {#if asiKind === "plus2" || asiKind === "plus1"}
              <select bind:value={asiA} aria-label="Ability to raise" data-testid="lvl-asi-a"><option value="">ability</option>
                {#each ABIL as a}<option value={a} disabled={preview.abilities?.[a] >= 20}>{ABIL_NAME[a]} ({preview.abilities?.[a]})</option>{/each}</select>
            {/if}
            {#if asiKind === "plus1"}
              <select bind:value={asiB} aria-label="Second ability to raise" data-testid="lvl-asi-b"><option value="">ability</option>
                {#each ABIL as a}<option value={a} disabled={a === asiA || preview.abilities?.[a] >= 20}>{ABIL_NAME[a]} ({preview.abilities?.[a]})</option>{/each}</select>
            {/if}
            {#if asiKind === "feat"}
              <select bind:value={featPick} aria-label="Feat" data-testid="lvl-feat" onchange={() => (featAbility = "")}><option value="">choose a feat</option>
                {#each preview.feats as f}<option value={f.slug} disabled={!f.ok}>{f.name}{f.ok ? "" : ` (${f.why})`}</option>{/each}</select>
              {#if featChooses(featPick)}
                <select bind:value={featAbility} aria-label="Ability the feat raises" data-testid="lvl-feat-ability"><option value="">ability</option>
                  {#each featChooses(featPick) ?? [] as a}<option value={a}>{ABIL_NAME[a]}</option>{/each}</select>
              {/if}
              {#if featOf(featPick)?.desc?.length}<p class="muted small-text">{featOf(featPick).desc[0]}</p>{/if}
            {/if}
          </fieldset>
        {/if}
        {#each preview.choices ?? [] as ch (ch.feature)}
          <fieldset class="lvl-pick" data-testid={`lvl-choice-${ch.feature}`}><legend>{ch.name}{ch.count > 1 ? ` (pick ${ch.count})` : ""}</legend>
            {#each picks[ch.feature] ?? [] as _, i}
              <select bind:value={picks[ch.feature][i]} aria-label={`${ch.name} ${i + 1}`} data-testid={`lvl-choice-${ch.feature}-${i}`}>
                <option value="">choose</option>
                {#each ch.options as o}<option value={o.slug} disabled={picks[ch.feature].some((x, j) => j !== i && x === o.slug)}>{o.name}</option>{/each}</select>
            {/each}
          </fieldset>
        {/each}
        {#if spellPicks.length}
          <fieldset class="lvl-pick" data-testid="lvl-spells"><legend>New {preview.spells.cls} spells
            ({[preview.spells.new_cantrips ? `${preview.spells.new_cantrips} cantrip${preview.spells.new_cantrips > 1 ? "s" : ""}` : "",
               preview.spells.new_spells ? `${preview.spells.new_spells} spell${preview.spells.new_spells > 1 ? "s" : ""} up to level ${preview.spells.max_level}` : ""].filter(Boolean).join(", ")})</legend>
            {#each spellPicks as _, i}
              <select bind:value={spellPicks[i]} aria-label={`New spell ${i + 1}`} data-testid={`lvl-spell-${i}`}><option value="">choose later</option>
                {#each spellList.filter((h) => !onSheet(h.slug)) as h}<option value={h.slug} disabled={spellPicks.some((x, j) => j !== i && x === h.slug)}>{h.name} ({h.level ? `level ${h.level}` : "cantrip"})</option>{/each}</select>
            {/each}
          </fieldset>
        {/if}
        <div class="row">
          <!-- when the level isn't due, Apply says it's the GM's call (T6.15); the server allows it either way -->
          {#if preview.advancement && !preview.advancement.ready}
            <button class="small" onclick={applyLevel} title="The level isn't due yet; take it only if your GM says so"
                    data-testid="lvl-apply">Apply anyway (GM's say-so)</button>
          {:else}<button class="small primary" onclick={applyLevel} data-testid="lvl-apply">Apply</button>{/if}
          <button class="small ghost" onclick={() => { preview = null; resetPicks(); }}>Cancel</button>
        </div>
      {/if}
    </section>

    <section>
      <h4>Notes</h4>
      <textarea rows="4" aria-label="Notes" value={s.notes} onchange={(e) => save((sh) => (sh.notes = (e.target as HTMLTextAreaElement).value))}></textarea>
    </section>
  </article>

  <dialog bind:this={castDlg} class="cast" aria-labelledby="cast-title" data-testid="cast-dialog"
          onclose={() => (castFor = null)} onclick={(e) => { if (e.target === castDlg) castDlg?.close(); }}>
    {#if castFor}
      <form method="dialog" class="stack" onsubmit={(e) => { e.preventDefault(); if (castPick) doCast(castFor, castHow(castPick)); }}>
        <h3 id="cast-title">Cast {castFor.name}</h3>
        <p class="muted small-text">{levelName(castFor.level)}{castFor.concentration ? ", concentration" : ""}{castFor.attack ? ", spell attack" : ""}{castFor.dc ? `, ${castFor.dc.toUpperCase()} save` : ""}</p>
        {#if castFor.level > 0}
        <fieldset class="stack">
          <legend>Slot</legend>
          {#each slotOptions as o (o.key)}
            <label><input type="radio" name="slot" value={o.key} bind:group={castPick} data-testid={`cast-slot-${o.key}`} /> {o.text}</label>
          {/each}
          {#if castFor.ritual_ok}
            <label><input type="radio" name="slot" value="ritual" bind:group={castPick} data-testid="cast-ritual" /> As a ritual (10 minutes longer, no slot)</label>
          {/if}
          {#if !slotOptions.length && !castFor.ritual_ok}<p class="muted">No free slot.</p>{/if}
        </fieldset>
        {/if}
        {#if castFor.slug === "mage-armor"}
          <label><input type="checkbox" bind:checked={castOther} data-testid="cast-other" /> on someone else, so it isn't added to this sheet</label>
        {/if}
        {#if castFor.grows && castLevel > castFor.level}
          <label>The higher slot raises <select bind:value={grows} data-testid="cast-grows">
            {#each castFor.grows as t}<option value={t}>the {t} damage</option>{/each}</select></label>
        {/if}
        {#if aimTokens.length}
          <fieldset class="stack aim" data-testid="cast-targets">
            <legend>Targets <span class="muted small-text" data-testid="cast-target-count">{aimCount} of {aimMax >= 50 ? "any number" : aimMax}{castFor.repeat ? `, a creature may take more than one ${castFor.slug === "magic-missile" ? "dart" : "beam"}` : ""}</span></legend>
            {#each aimTokens as t (t.id)}
              {#if castFor.repeat}
                <label class="row"><input type="number" class="count" min="0" max={aimMax} value={aim[t.id] ?? 0}
                       aria-label={`${castFor.slug === "magic-missile" ? "Darts" : "Beams"} at ${t.name}`} data-testid={`cast-target-${t.id}`}
                       oninput={(e) => { const n = Math.max(0, Math.floor(Number((e.target as HTMLInputElement).value) || 0));
                                         aim = { ...aim, [t.id]: n }; }} /> {t.name}{t.hidden ? " (hidden)" : ""}</label>
              {:else}
                <label><input type="checkbox" checked={!!aim[t.id]} disabled={!aim[t.id] && aimCount >= aimMax}
                       data-testid={`cast-target-${t.id}`}
                       onchange={(e) => { const { [t.id]: _, ...rest } = aim; aim = (e.target as HTMLInputElement).checked ? { ...rest, [t.id]: 1 } : rest; }} />
                  {t.name}{t.hidden ? " (hidden)" : ""}</label>
              {/if}
            {/each}
            <p class="muted small-text">{castFor.attack ? "An attack roll for each pick, against its AC." : castFor.asks
              ? "Each pick makes the save, and any damage is rolled once." : "Each pick gets its own card."}
              With none picked, the card goes to the log.</p>
          </fieldset>
        {/if}
        {#if castError}<p class="error" data-testid="cast-error">{castError}</p>{/if}
        <div class="row">
          <button class="primary" disabled={!castPick || casting || aimCount > aimMax} data-testid="cast-go">Cast</button>
          <button type="button" class="ghost" onclick={() => castDlg?.close()} data-testid="cast-cancel">Cancel</button>
        </div>
      </form>
    {/if}
  </dialog>

  <dialog bind:this={cardDlg} class="spellcard" aria-label={card?.name ?? "Spell"} data-testid="spell-card-dialog"
          onclose={() => (card = null)} onclick={(e) => { if (e.target === cardDlg) cardDlg?.close(); }}>
    {#if card}
      <SpellCard d={card} {roll} />
      <div class="row end"><button class="small" onclick={() => cardDlg?.close()} data-testid="spell-card-close">Close</button></div>
    {/if}
  </dialog>
{/if}

<style>
  .sheet { display: flex; flex-direction: column; gap: 0.75rem; }
  .ready { color: var(--verdigris); font-weight: 600; }
  .atk .notes { flex-basis: 100%; color: var(--muted); }
  .armed { border-color: var(--brass); color: var(--brass); }
  .aim .count { width: 3.5rem; }
  .alert { position: sticky; top: var(--s2); z-index: 5; display: flex; gap: var(--s2); align-items: center;
           justify-content: space-between; background: var(--raised); border: 1px solid var(--blood); color: var(--blood);
           border-radius: var(--r-panel); padding: var(--s2) var(--s3); box-shadow: var(--shadow-float); }
  h3, h4 { margin: 0.2rem 0; }
  .head { flex-wrap: wrap; align-items: baseline; }
  .insp { display: inline-flex; gap: var(--s2); align-items: center; flex-wrap: wrap; }
  .top { gap: 0.75rem; flex-wrap: wrap; align-items: stretch; }
  .stat { background: var(--panel); border: 1px solid var(--line); border-radius: 8px; padding: 0.4rem 0.7rem;
          display: flex; flex-direction: column; align-items: center; color: var(--text); min-width: 4.5rem; }
  .stat b { font-size: 1.3rem; }
  .hp input { width: 4.5rem; }
  .why { display: block; font-size: var(--fs-cap); color: var(--blood); font-weight: normal; }
  .modes { display: flex; flex-wrap: wrap; gap: var(--s2); align-items: center; margin: 0; }
  .changes { display: flex; flex-wrap: wrap; gap: var(--s1) var(--s2); align-items: center; }
  .play { display: grid; grid-template-columns: 1fr 1fr; gap: 1rem; }
  .play > section, .spells { background: var(--panel); border: 1px solid var(--line); border-radius: var(--r-panel); padding: var(--s2) var(--s3); min-width: 0; }
  .grid { display: grid; grid-template-columns: repeat(3, 1fr); gap: 1rem; }
  @media (max-width: 860px) { .grid, .play { grid-template-columns: 1fr; } }
  .line { display: flex; gap: 0.4rem; align-items: center; margin-bottom: 0.2rem; flex-wrap: wrap; }
  .line .name { min-width: 7rem; }
  .res { border-bottom: 1px solid var(--hairline); padding-bottom: var(--s1); }
  .res .detail { flex-basis: 100%; }
  .count { font-variant-numeric: tabular-nums; }
  .pips { display: inline-flex; gap: 3px; }
  .pip { width: 0.7rem; height: 0.7rem; border-radius: 50%; border: 1px solid var(--control); display: inline-block; }
  .pip.on { background: var(--brass); border-color: var(--brass); }
  .pip.on-pact.on { background: var(--arcane); border-color: var(--arcane); }
  .slots { gap: var(--s3); flex-wrap: wrap; margin: var(--s1) 0 var(--s2); }
  .slot { display: inline-flex; gap: 3px; align-items: center; }
  .cap { text-transform: capitalize; }
  .lvl summary, .fold summary { cursor: pointer; }
  .lvl { margin-top: var(--s1); }
  .spell { display: grid; grid-template-columns: minmax(0, 1fr) auto auto auto; gap: 0.2rem 0.4rem; align-items: center;
           padding: 2px 0; border-bottom: 1px solid var(--hairline); }
  .sname { display: flex; gap: 0.3rem; align-items: center; flex-wrap: wrap; min-width: 0; }
  .spell .link { padding: 0.1rem 0.2rem; text-align: left; border-color: transparent; text-decoration: underline dotted; }
  .why-line { grid-column: 1 / -1; }
  .why.inline { display: inline; margin-left: auto; margin-right: var(--s2); }
  @media (max-width: 600px) {
    .prep-word { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); white-space: nowrap; }
  }
  .add summary { cursor: pointer; color: var(--muted); margin-top: var(--s1); }
  .add form, .add .row { margin-top: var(--s1); flex-wrap: wrap; }
  .amt { width: 4rem; }
  .skill { width: 100%; display: flex; justify-content: space-between; padding: 0.15rem 0.5rem; margin-bottom: 2px; }
  .conds input[type="number"] { width: 3.5rem; }
  .conds { display: grid; grid-template-columns: repeat(auto-fill, minmax(140px, 1fr)); }
  .fold { border-top: 1px solid var(--hairline); padding-top: var(--s2); }
  .feature { margin-left: var(--s3); }
  .gains { display: grid; grid-template-columns: repeat(auto-fill, minmax(220px, 1fr)); gap: var(--s2) var(--s3); }
  .gains h5 { margin: var(--s2) 0 0.2rem; }
  h5.sub { margin: var(--s3) 0 var(--s1); font-size: var(--fs-sm); color: var(--muted); font-weight: 600; letter-spacing: 0.02em; }
  .gains p { margin: 0 0 0.3rem; }
  .plain { list-style: none; margin: 0; padding: 0; }
  .lvl-pick { display: flex; flex-wrap: wrap; gap: var(--s2); align-items: center; border: 1px solid var(--hairline);
              border-radius: var(--r-panel); margin: var(--s2) 0; }
  .lvl-pick select { max-width: 100%; }
  .feature p { margin: 0.2rem 0 0.4rem; }
  textarea { width: 100%; }
  dialog { background: var(--surface); color: var(--text); border: 1px solid var(--control); border-radius: var(--r-panel);
           box-shadow: var(--shadow-float); max-width: min(32rem, 94vw); min-width: min(20rem, 90vw); }
  dialog.spellcard { background: transparent; border: none; box-shadow: none; padding: 0; max-height: 90vh; }
  dialog::backdrop { background: var(--scrim); }
  fieldset { border: 1px solid var(--hairline); border-radius: var(--r-control); }
  .end { justify-content: flex-end; margin-top: var(--s2); }
</style>
