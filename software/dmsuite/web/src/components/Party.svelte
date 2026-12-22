<script lang="ts">
  // The party (T4.8–T4.10, GMs only): call rests, build and award loot, award XP or grant milestone levels.
  import { api } from "../lib/api";
  import { ask } from "../lib/confirm.svelte";

  let { campaign, changes = 0 }: { campaign: number; changes?: number } = $props();

  type Pc = { id: number; name: string; level: number; hp: number | null; max_hp: number; broken?: boolean;
              hit_dice_left: Record<string, number>; coins: Record<string, number>; xp: number;
              next_xp: number | null; levels_granted: number; ready: boolean;
              ac: number; passives: { perception: number; insight: number; investigation: number } };
  type Item = { name: string; qty: number; notes?: string; slug?: string; to: number | null };
  const COINS = ["cp", "sp", "ep", "gp", "pp"];
  const RARITIES = ["common", "uncommon", "rare", "very rare", "legendary", "artifact"];

  let mode = $state("milestone");
  let problem = $state<string | null>(null);
  let pcs = $state<Pc[]>([]);
  let rest = $state<any>(null);
  let picked = $state<Record<number, boolean>>({});
  let error = $state("");
  let notice = $state("");
  // loot parcel
  let coins = $state<Record<string, number>>({});
  let items = $state<Item[]>([]);
  let lines = $state("");
  let encounters = $state<{ slug: string; name: string; total_xp?: number; error?: string }[]>([]);
  let fromEnc = $state("");
  let tables = $state<{ id: string; name: string; ok: boolean }[]>([]);
  let tableId = $state("");
  let rarity = $state("uncommon");
  let remainder = $state<Record<string, number> | null>(null);
  // advancement
  let xpAmount = $state(0);
  let xpEnc = $state("");

  const chosen = $derived(pcs.filter((p) => picked[p.id] && !p.broken).map((p) => p.id));
  const anyCoins = $derived(Object.values(coins).some((v) => v > 0));
  const canAward = $derived((anyCoins ? chosen.length > 0 : true) && (anyCoins || items.some((i) => i.to !== null)));
  const dice = (d: Record<string, number>) => Object.entries(d).map(([k, v]) => `${v}${k}`).join(" ") || "none";
  const coinText = (c: Record<string, number>) => COINS.filter((k) => c[k]).map((k) => `${c[k]} ${k}`).join(", ");

  let seq = 0;
  let loading = $state(true);
  async function load() {
    const mine = ++seq;
    try {
      const p = await api("GET", `/api/campaigns/${campaign}/party`);
      if (mine !== seq) return;
      mode = p.mode; problem = p.problem; pcs = p.pcs; rest = p.rest;
    } catch (err) { error = (err as Error).message; }
    finally { if (mine === seq) loading = false; }
  }
  async function loadLists() {
    try { encounters = await api("GET", `/api/campaigns/${campaign}/encounters`); } catch { encounters = []; }
    try { tables = (await api("GET", `/api/campaigns/${campaign}/rolltables`)).filter((t: any) => t.ok); }
    catch { tables = []; }
  }
  $effect(() => { campaign; loadLists(); });
  $effect(() => { changes; campaign; load(); });

  // one request at a time, so a double click can't call two rests (review P13);
  // the buttons are off meanwhile, so a click isn't taken and dropped
  let busy = $state(false);
  async function act(fn: () => Promise<void>) {
    if (busy) return;
    busy = true; error = ""; notice = "";
    try { await fn(); await load(); } catch (err) { error = (err as Error).message; } finally { busy = false; }
  }
  // the names of the ticked characters, for a confirm
  const who = () => pcs.filter((p) => chosen.includes(p.id)).map((p) => p.name).join(", ");
  // a long rest moves the clock eight hours and resets what it resets, so it asks first (T6.12)
  async function longRest() {
    if (await ask({ title: "Take a long rest?", body: `Eight hours pass on the calendar, and ${who()} get back hit points, hit dice and spell slots.`,
                    ok: "Long rest" })) callRest("long");
  }
  async function grantLevel() {
    if (await ask({ title: "Grant a level?", body: `${who()} can each take a new level from their sheet.`, ok: "Grant a level" })) grant();
  }
  const callRest = (kind: "short" | "long") => act(async () => {
    const r = await api("POST", `/api/campaigns/${campaign}/rest`, { kind, chars: chosen });
    const no = r.chars.filter((c: any) => !c.benefit);
    notice = `${kind === "long" ? "Long" : "Short"} rest taken.` + (no.length ? " " + no.map((c: any) => c.reason).join("; ") : "");
  });
  const finishRest = () => act(async () => { await api("POST", `/api/campaigns/${campaign}/rest/finish`); });

  function addParsed(p: { coins: Record<string, number>; items: { name: string; qty: number; slug?: string }[] }) {
    const c = { ...coins };
    for (const [k, v] of Object.entries(p.coins)) c[k] = (c[k] ?? 0) + v;
    coins = c;
    items = [...items, ...p.items.map((i) => ({ ...i, to: chosen[0] ?? null }))];
  }
  const parseLines = () => act(async () => {
    addParsed(await api("POST", `/api/campaigns/${campaign}/loot/parse`, { lines: lines.split("\n") }));
    lines = "";
  });
  const parseEncounter = () => act(async () => {
    addParsed(await api("POST", `/api/campaigns/${campaign}/loot/parse`, { encounter: fromEnc }));
  });
  const rollTable = () => act(async () => {
    const r = await api("POST", `/api/campaigns/${campaign}/rolltables/roll`, { id: tableId, show: false });
    if (r.problems?.length) throw new Error(r.problems.join("; "));
    addParsed(await api("POST", `/api/campaigns/${campaign}/loot/parse`, { lines: [r.text] }));
  });
  const magicItem = () => act(async () => {
    const m = await api("POST", `/api/campaigns/${campaign}/loot/magic-item`, { rarity });
    items = [...items, { name: m.name, slug: m.slug, qty: 1, notes: `${m.rarity} magic item`, to: chosen[0] ?? null }];
  });
  const award = () => act(async () => {
    const body = { coins, split: chosen, items: items.filter((i) => i.to !== null) };
    const r = await api("POST", `/api/campaigns/${campaign}/loot/award`, body);
    remainder = Object.keys(r.remainder).length ? r.remainder : null;
    coins = {}; items = items.filter((i) => i.to === null);
    notice = "Loot awarded.";
  });
  const awardXp = () => act(async () => {
    const body = xpEnc ? { chars: chosen, encounter: xpEnc } : { chars: chosen, amount: xpAmount };
    const r = await api("POST", `/api/campaigns/${campaign}/xp`, body);
    notice = `${r.each} XP each` + (r.remainder ? `, ${r.remainder} left over` : "") + ".";
  });
  const grant = () => act(async () => {
    await api("POST", `/api/campaigns/${campaign}/milestone`, { chars: chosen });
    notice = "Level granted. Each player takes it with Level up on their sheet.";
  });
</script>

<div class="stack" data-testid="party" aria-busy={busy}>
  {#if problem}<p class="error">{problem}</p>{/if}
  <div class="panel stack">
    <div class="row"><h3>Party</h3>
      <span class="muted">levels by {mode === "xp" ? "XP" : "milestones"}</span>
      <button class="ghost small" disabled={!pcs.length} onclick={() => { const all = !pcs.every((p) => picked[p.id]);
        picked = Object.fromEntries(pcs.map((p) => [p.id, all])); }} data-testid="party-all">All</button></div>
    <table>
      <thead><tr><th></th><th>Name</th><th>Level</th><th>HP</th><th>AC</th><th title="Passive Perception, Insight and Investigation">Passives</th><th>Hit dice</th><th>Coins</th>
        <th>{mode === "xp" ? "XP" : "Granted"}</th></tr></thead>
      <tbody>
        {#each pcs as p (p.id)}
          <tr data-testid="party-row">
            <td><input type="checkbox" bind:checked={picked[p.id]} disabled={p.broken} data-testid="party-pick" /></td>
            <td>{p.name}{#if p.ready}<span class="tag hit" data-testid="party-ready">level ready</span>{/if}</td>
            {#if p.broken}<td colspan="7" class="muted">sheet needs fixing</td>
            {:else}
              <td>{p.level}</td><td data-testid="party-hp">{p.hp ?? "?"}/{p.max_hp}</td><td data-testid="party-ac">{p.ac}</td>
              <td class="passives" data-testid="party-passives"><span title="Passive Perception">Per {p.passives.perception}</span> <span title="Passive Insight">Ins {p.passives.insight}</span> <span title="Passive Investigation">Inv {p.passives.investigation}</span></td><td>{dice(p.hit_dice_left)}</td>
              <td data-testid="party-coins">{coinText(p.coins) || "none"}</td>
              <td data-testid="party-xp">{mode === "xp" ? `${p.xp}${p.next_xp ? ` / ${p.next_xp}` : ""}` : p.levels_granted}</td>
            {/if}
          </tr>
        {/each}
      </tbody>
    </table>
    {#if loading}<p class="muted" data-testid="loading">Loading the party…</p>
    {:else if !pcs.length}<p class="muted">No characters yet.</p>{/if}
  </div>

  <div class="panel stack">
    <h3>Rest</h3>
    <div class="row">
      <button disabled={busy || !chosen.length} onclick={() => callRest("short")} data-testid="rest-short">Short rest (1 hour)</button>
      <button disabled={busy || !chosen.length} onclick={longRest} data-testid="rest-long">Long rest (8 hours)</button>
      {#if rest}<span class="muted" data-testid="rest-open">short rest open: players spend hit dice</span>
        <button class="ghost small" disabled={busy} onclick={finishRest} data-testid="rest-finish">End short rest</button>{/if}
    </div>
  </div>

  <div class="panel stack">
    <h3>Loot</h3>
    <div class="row">
      {#each COINS as k}
        <label>{k} <input type="number" min="0" style="width:5rem" value={coins[k] ?? 0} data-testid={`loot-${k}`}
          onchange={(e) => (coins = { ...coins, [k]: Number((e.target as HTMLInputElement).value) })} /></label>
      {/each}
    </div>
    <p class="muted small-text">Coins split evenly among the ticked characters; what doesn't divide is yours to place.</p>
    {#each items as it, i}
      <div class="row" data-testid="loot-item">
        <input type="number" min="1" style="width:4rem" bind:value={it.qty} aria-label="Quantity" />
        <input class="grow" bind:value={it.name} aria-label="Item" oninput={() => (it.slug = undefined)} />
        {#if it.slug}<span class="chip" title="The sheet will open its card and count what it does">linked</span>{/if}
        <select bind:value={it.to} aria-label="Goes to" data-testid="loot-to">
          <option value={null}>to…</option>
          {#each pcs.filter((p) => !p.broken) as p}<option value={p.id}>{p.name}</option>{/each}
        </select>
        <button class="ghost small" onclick={() => (items = items.filter((_, j) => j !== i))}>Remove</button>
      </div>
    {/each}
    <textarea rows="2" aria-label="Loot lines" placeholder={"One per line: 30 gp, 2 x Potion of healing, a silver ring"} bind:value={lines}
      data-testid="loot-lines"></textarea>
    <div class="row">
      <button class="small" disabled={busy || !lines.trim()} onclick={parseLines} data-testid="loot-add">Add lines</button>
      <select bind:value={fromEnc} aria-label="Loot from an encounter" data-testid="loot-enc"><option value="">from an encounter…</option>
        {#each encounters.filter((e) => !e.error) as e}<option value={e.slug}>{e.name}</option>{/each}</select>
      <button class="small" disabled={busy || !fromEnc} onclick={parseEncounter}>Add its loot</button>
      <select bind:value={tableId} aria-label="Treasure table"><option value="">roll a table…</option>
        {#each tables as t}<option value={t.id}>{t.name}</option>{/each}</select>
      <button class="small" disabled={busy || !tableId} onclick={rollTable}>Roll</button>
      <select bind:value={rarity} aria-label="Rarity">{#each RARITIES as r}<option value={r}>{r}</option>{/each}</select>
      <button class="small" disabled={busy} onclick={magicItem} data-testid="loot-magic">Random magic item</button>
    </div>
    <div class="row">
      <button disabled={busy || !canAward} onclick={award} data-testid="loot-award">Award</button>
      {#if remainder}<span data-testid="loot-remainder">left over to place: {coinText(remainder)}</span>{/if}
    </div>
  </div>

  <div class="panel stack">
    <h3>{mode === "xp" ? "Experience" : "Milestones"}</h3>
    {#if mode === "xp"}
      <div class="row">
        <input type="number" min="1" style="width:7rem" bind:value={xpAmount} disabled={!!xpEnc} aria-label="XP each" data-testid="xp-amount" />
        <select bind:value={xpEnc} aria-label="XP from an encounter"><option value="">or an encounter's XP…</option>
          {#each encounters.filter((e) => !e.error) as e}<option value={e.slug}>{e.name} ({e.total_xp} XP)</option>{/each}</select>
        <button disabled={busy || !chosen.length || (!xpEnc && !(xpAmount > 0))} onclick={awardXp} data-testid="xp-award">Award XP</button>
      </div>
      <p class="muted small-text">Split evenly among the ticked characters.</p>
    {:else}
      <button disabled={busy || !chosen.length} onclick={grantLevel} data-testid="milestone-grant">Grant a level</button>
    {/if}
  </div>
  {#if notice}<p data-testid="party-notice">{notice}</p>{/if}
  {#if error}<p class="error" data-testid="party-error">{error}</p>{/if}
</div>

<style>
  table { border-collapse: collapse; width: 100%; }
  th, td { text-align: left; padding: 0.2rem 0.4rem; border-bottom: 1px solid var(--line); }
  .tag { margin-left: 0.4rem; }
  .hit { border-color: var(--verdigris); color: var(--verdigris); }
  .grow { flex: 1; min-width: 10rem; }
  .passives span { display: inline-block; white-space: nowrap; }
  .passives span + span { margin-left: var(--s2); }
</style>
