<script lang="ts">
  // The selected token (TASKS T2.8): HP, conditions and damage for those allowed; a health word otherwise.
  import { untrack } from "svelte";
  import { api, upload } from "../lib/api";
  import { artProblem } from "../lib/uploads";
  import { ask } from "../lib/confirm.svelte";
  import { ATTACK_COVERS, ordinal, signed, type AttackCover, type Roller } from "../lib/fmt";
  import Stabilise from "./Stabilise.svelte";

  const CONDITIONS = ["blinded", "charmed", "deafened", "frightened", "grappled", "incapacitated", "invisible",
                      "paralyzed", "petrified", "poisoned", "prone", "restrained", "stunned", "unconscious"];
  let { campaign, token, isGm, me, changed, roll, targets, everyone = [], prev = null,
        showBlock = $bindable(false), mtarget = $bindable(""), mcover = $bindable("") }:
    { campaign: number; token: any; isGm: boolean; me: number; changed: () => void; roll: Roller;
      targets: { id: number; name: string }[];
      /** for a monster's attacks: every other token the GM can aim at, and the one selected before this */
      everyone?: { id: number; name: string }[]; prev?: number | null;
      /** the stat block, shown over the map by MapView, and the target its attacks aim at */
      showBlock?: boolean; mtarget?: string;
      /** the cover the monster's target has (T6.29) */
      mcover?: AttackCover | "" } = $props();
  let amount = $state(0);
  let error = $state("");
  const mine = $derived(token.controllers?.includes(me));
  const canHurt = $derived(isGm || (mine && token.kind === "pc"));
  const url = $derived(`/api/campaigns/${campaign}/tokens/${token.id}`);

  async function run(f: () => Promise<unknown>) {
    error = "";
    try { await f(); changed(); } catch (e) { error = (e as Error).message; }
  }
  // a critical hit on a dying PC is two death save failures (T3.15, review D5)
  let crit = $state(false);
  // the attacker's choice to knock a creature out when a melee hit drops it to 0 (T6.30)
  let ko = $state(false);
  const hit = (sign: number) => run(async () => {
    await api("POST", `${url}/damage`, { amount: sign * Math.abs(amount), ...(sign > 0 && crit ? { crit: true } : {}),
                                         ...(sign > 0 && ko ? { ko: true } : {}) });
    crit = false; ko = false;
  });
  // a dying PC (T6.30): at 0 HP, neither stable nor dead
  const dying = $derived(token.kind === "pc" && token.hp === 0 && token.character != null && !!token.death
                         && !token.death.stable && !token.death.dead);
  const patch = (body: object) => run(() => api("PATCH", url, body));
  // Your own character's attacks, rolled from the map against a chosen target (T2.14)
  let attacks = $state<any[]>([]);
  let target = $state("");
  let cover = $state<AttackCover | "">("");
  // a number, so a reload (a new token object with the same character) doesn't refetch (review X1)
  const charId = $derived<number | null>(token.kind === "pc" && mine ? token.character ?? null : null);
  $effect(() => {
    const cid = charId;
    attacks = [];
    if (cid == null) return;
    let live = true;
    api("GET", `/api/campaigns/${campaign}/characters/${cid}`)
      .then((c: any) => { if (live) attacks = c.derived?.attacks ?? []; })
      .catch(() => {});
    return () => { live = false; };
  });
  // the target is a token id, judged by the server against its AC (T3.10)
  $effect(() => { if (target && !targets.some((t) => String(t.id) === target)) target = ""; });
  const aim = () => (target ? Number(target) : undefined);
  // the attack comes from this token, so the server can tell "within 5 ft" (T6.29); cover only with a target
  const from = () => (target ? { from: token.id, ...(cover ? { cover } : {}) } : {});

  // Vision (T3.9): darkvision in feet (blank keeps the stat block's or race's) and a carried light
  const LIGHTS = ["torch", "lantern", "light", "candle"];
  let dv = $state("");
  const tokId = $derived(token.id);
  // reset only when another token is picked: `token` is a new object on every reload (review U3)
  $effect(() => { tokId; untrack(() => { dv = token.vision?.darkvision != null ? String(token.vision.darkvision) : ""; }); });
  const lightName = $derived(typeof token.light === "string" ? token.light : token.light ? "custom" : "");
  function setDarkvision() {
    const n = dv.trim() === "" ? null : Number(dv);
    if (n !== null && (!Number.isInteger(n) || n < 0 || n > 300)) { error = "darkvision is 0 to 300 ft"; return; }
    patch({ vision: { darkvision: n } });
  }

  // the token's picture (T6.37): a file from the GM's computer, checked here and then by the server
  let artInput: HTMLInputElement | undefined = $state();
  async function pickArt(f: File | null | undefined) {
    error = "";
    if (!f) return;
    const why = artProblem(f);
    if (why) { error = why; if (artInput) artInput.value = ""; return; }
    await run(async () => {
      const a = await upload(`/api/campaigns/${campaign}/assets`, f);
      await api("PATCH", url, { art: a.hash });
    });
    if (artInput) artInput.value = "";
  }

  // a condition for a length of in-game time (T6.41): a timer on the clock takes it off again
  let tCond = $state("poisoned");
  let tN = $state(1);
  let tUnit = $state("60");
  const timed = () => run(() => api("POST", `/api/campaigns/${campaign}/timers`,
                                    { token: token.id, condition: tCond, minutes: Math.round(Number(tN) * Number(tUnit)) }));

  // concentration (T3.16): GMs for any token, a player for their own PC
  let spell = $state("");
  $effect(() => { tokId; untrack(() => { spell = token.concentration ?? ""; }); });
  const canConc = $derived(isGm || (mine && token.kind === "pc"));
  const concentrate = (name: string | null) => run(() => api("POST", `${url}/concentration`, { spell: name }));

  // a monster's stat block at the table (T6.26-T6.28): the GM opens it from the token, aims its attacks at a
  // token (the one selected before this, or a pick), and marks recharge, uses and legendary actions
  const isMonster = $derived(isGm && token.kind === "monster" && !!token.monster);
  // a new token, or a new "selected before", resets the pick (the map may tell us the second after the first)
  $effect(() => { tokId; const p = prev; untrack(() => { mtarget = p !== null && everyone.some((t) => t.id === p) ? String(p) : ""; mcover = ""; }); });
  $effect(() => { if (mtarget && !everyone.some((t) => String(t.id) === mtarget)) mtarget = ""; });
  const reset = () => run(() => api("POST", `${url}/monster`, { op: "reset" }));
  // recharge actions and per-day uses at a glance (T6.46), read from the block's features
  let counted = $state<{ name: string; recharge: number | null; uses: number | null }[]>([]);
  let slotMax = $state<[number, number][]>([]);             // spell slots by level (T6.63)
  $effect(() => {
    const id = tokId, on = isMonster;
    counted = []; slotMax = [];
    if (!on) return;
    let live = true;
    api("GET", `/api/campaigns/${campaign}/tokens/${id}/monster`)
      .then((r: any) => { if (!live) return;
        counted = Object.entries(r.features?.actions ?? {})
          .filter(([, f]: [string, any]) => f.section !== "legendary" && (f.recharge || f.uses))
          .map(([name, f]: [string, any]) => ({ name, recharge: f.recharge ?? null, uses: f.uses ?? null }));
        slotMax = Object.entries(r.features?.slots ?? {}).map(([lv, n]) => [Number(lv), Number(n)] as [number, number]); })
      .catch(() => {});
    return () => { live = false; };
  });
  const slotsLeft = (lv: number, n: number) => n - Number(token.monster_state?.slots?.[String(lv)] ?? 0);
  // a short or long rest for this one creature (T6.62)
  const rest = (kind: "short" | "long") => run(() => api("POST", `${url}/monster`, { op: `${kind}_rest` }));
  const isSpent = (name: string) => (token.monster_state?.spent ?? []).includes(name);
  const usedOf = (name: string) => Number(token.monster_state?.used?.[name] ?? 0);

  // undo the last damage or healing (T6.48): the GM's for any token, a player's own on their PC
  let lastChange = $state<{ id: string; amount: number; undoable: boolean } | null>(null);
  const hpKey = $derived(JSON.stringify([token.id, token.hp, token.temp_hp, token.conditions, token.concentration, token.death]));
  $effect(() => {
    hpKey;
    const ok = canHurt && token.hp !== undefined && token.hp !== null;
    lastChange = null;
    if (!ok) return;
    let live = true;
    api("GET", `${url}/hp-history`).then((r: any) => { if (live) lastChange = r.changes?.[0] ?? null; }).catch(() => {});
    return () => { live = false; };
  });
  const undoHp = () => run(() => api("POST", `${url}/hp-undo`, { id: lastChange?.id }));

  function toggle(c: string) {
    const now: string[] = token.conditions ?? [];
    patch({ conditions: now.includes(c) ? now.filter((x) => x !== c) : [...now, c] });
  }
</script>

<div class="panel stack tp" data-testid="token-panel">
  <div class="row head"><b class="serif tp-name" data-testid="tp-name">{token.name}</b><span class="muted">{token.kind}</span>
    {#if token.hidden}<span class="tag">hidden</span>{/if}{#if token.layer === "gm"}<span class="tag">GM layer</span>{/if}
    {#if token.fallen}<span class="tag fallen" data-testid="tp-fallen">{token.fallen}</span>{/if}</div>
  {#if token.hp !== undefined && token.hp !== null}
    <div data-testid="tp-hp">HP <b>{token.hp}</b> / {token.hp_max ?? "?"}{#if token.temp_hp} <span class="muted">+{token.temp_hp} temp</span>{/if}
      {#if token.ac !== null && token.ac !== undefined}<span class="muted"> · AC {token.ac}</span>{/if}</div>
  {:else if token.health}
    <div data-testid="tp-health">Looks <b>{token.health}</b></div>
  {/if}
  {#if canHurt && token.hp !== undefined && token.hp !== null}
    <div class="row">
      <input type="number" min="0" bind:value={amount} aria-label="Hit points to take or restore" data-testid="tp-amount" />
      <button class="small" onclick={() => hit(1)} data-testid="tp-damage">Damage</button>
      <button class="small ghost" onclick={() => hit(-1)} data-testid="tp-heal">Heal</button>
      {#if token.kind === "pc" && token.hp === 0}<label class="small-text"><input type="checkbox" bind:checked={crit} data-testid="tp-crit" /> crit</label>{/if}
      {#if isGm && token.hp > 0}<label class="small-text" title="A melee hit that drops it to 0 knocks it out instead: unconscious and stable">
        <input type="checkbox" bind:checked={ko} data-testid="tp-ko" /> knock out</label>{/if}
    </div>
  {/if}
  {#if lastChange?.undoable}
    <div class="row small-text" data-testid="tp-undo-row">
      <span class="muted">last: {lastChange.amount > 0 ? `${lastChange.amount} damage` : lastChange.amount < 0 ? `${-lastChange.amount} healed` : "no change"}</span>
      <button class="small ghost" onclick={undoHp} data-testid="tp-undo" title="Puts back HP, temporary HP, death saves and what the change caused">Undo</button>
    </div>
  {/if}
  {#if dying}<Stabilise {campaign} char={token.character} {isGm} {me} {changed} tries={token.death?.tries ?? 0} />{/if}
  {#if (token.conditions ?? []).length}<div class="row">{#each token.conditions as c}<span class="tag">{c}</span>{/each}</div>{/if}
  {#if token.concentration}<div class="row"><span class="tag" data-testid="tp-conc">concentrating: {token.concentration}</span>
    {#if canConc}<button class="ghost small" onclick={() => concentrate(null)} data-testid="tp-conc-end">End</button>{/if}</div>
  {:else if canConc}
    <form class="row small-text" onsubmit={(e) => { e.preventDefault(); if (spell.trim()) concentrate(spell.trim()); }}>
      <input placeholder="Concentrating on…" aria-label="Concentrating on" maxlength="80" bind:value={spell} data-testid="tp-conc-spell" />
      <button class="small ghost" disabled={!spell.trim()} data-testid="tp-conc-set">Set</button></form>
  {/if}
  {#if isGm}
    {#if token.kind !== "pc"}
      <details><summary class="small-text">Conditions</summary>
        <div class="conds">{#each CONDITIONS as c}
          <label class="small-text"><input type="checkbox" checked={(token.conditions ?? []).includes(c)} onchange={() => toggle(c)} /> {c}</label>
        {/each}</div>
      </details>
    {/if}
    <form class="row small-text timed" onsubmit={(e) => { e.preventDefault(); timed(); }} data-testid="tp-timed">
      <select bind:value={tCond} aria-label="Condition for a time" data-testid="tp-timed-cond">
        {#each CONDITIONS as c}<option value={c}>{c}</option>{/each}</select>
      <label class="row">for <input type="number" min="1" max="9999" bind:value={tN} aria-label="How long" data-testid="tp-timed-n" /></label>
      <select bind:value={tUnit} aria-label="Unit of time" data-testid="tp-timed-unit">
        <option value="1">min</option><option value="60">hours</option><option value="1440">days</option></select>
      <button class="small" data-testid="tp-timed-add" title="Puts the condition on now; the in-game clock takes it off">Start</button>
    </form>
    <div class="row small-text" data-testid="tp-vision">
      <label>light <select value={lightName} onchange={async (e) => { const el = e.target as HTMLSelectElement;
                              await patch({ vision: { light: el.value || null } });
                              if (error) el.value = lightName; }}
                            data-testid="tp-light">
        <option value="">none</option>{#each LIGHTS as l}<option value={l}>{l}</option>{/each}
        {#if lightName === "custom"}<option value="custom" disabled>custom</option>{/if}</select></label>
      <label>darkvision <input type="text" inputmode="numeric" size="4" bind:value={dv}
                               placeholder={String(token.senses?.darkvision ?? 0)} onchange={setDarkvision}
                               data-testid="tp-darkvision" /> ft</label>
    </div>
    <div class="row small-text art" data-testid="tp-art">
      <label class="filebtn">{token.art ? "Change picture" : "Add a picture"}
        <input class="visually-hidden" type="file" accept=".png,.jpg,.jpeg,.webp,image/png,image/jpeg,image/webp"
               bind:this={artInput} onchange={(e) => pickArt((e.target as HTMLInputElement).files?.[0])} data-testid="tp-art-file" /></label>
      {#if token.art}<button class="small quiet" onclick={() => patch({ art: null })} data-testid="tp-art-clear">Remove picture</button>{/if}
      <span class="muted">PNG, JPEG or WebP, up to 20 MB</span>
    </div>
    <div class="row">
      <button class="small ghost" onclick={() => patch({ hidden: !token.hidden })} data-testid="tp-hide">{token.hidden ? "Reveal" : "Hide"}</button>
      <button class="small ghost" onclick={() => patch({ layer: token.layer === "gm" ? "token" : "gm" })}>{token.layer === "gm" ? "To token layer" : "To GM layer"}</button>
      <button class="small danger" data-testid="tp-delete"
              onclick={async () => { if (await ask({ title: `Remove ${token.name}?`, body: "The token leaves the map and initiative. There's no undo.",
                                                     ok: "Remove", danger: true })) run(() => api("DELETE", url)); }}>Remove</button>
      <button class="small ghost" onclick={() => run(() => api("POST", `/api/campaigns/${campaign}/initiative/add`, { tokens: [token.id] }))}
              title="Adds it to the order if it isn't there, such as a fallen monster healed back up"
              data-testid="tp-init">To initiative</button>
    </div>
  {/if}
  {#if isMonster}
    <div class="stack mb" data-testid="tp-monster">
      <div class="row wrap">
        <button class="small" onclick={() => (showBlock = !showBlock)} aria-expanded={showBlock} data-testid="tp-statblock">
          {showBlock ? "Hide stat block" : "Stat block"}</button>
        <label class="row small-text">target
          <select bind:value={mtarget} data-testid="tp-target"><option value="">none</option>
            {#each everyone as t (t.id)}<option value={String(t.id)}>{t.name}</option>{/each}</select></label>
        {#if mtarget}<select bind:value={mcover} aria-label="The target's cover" data-testid="tp-cover">
          {#each ATTACK_COVERS as [v, l]}<option value={v}>{l}</option>{/each}</select>{/if}
        <label class="row small-text" title="Level 3 or more gives disadvantage on its saves">exhaustion
          <select value={String(token.monster_state?.exhaustion ?? 0)} data-testid="tp-exhaustion"
                  onchange={(e) => run(() => api("POST", `${url}/monster`, { op: "exhaustion", level: Number((e.target as HTMLSelectElement).value) }))}>
            {#each [0, 1, 2, 3, 4, 5, 6] as n}<option value={String(n)}>{n}</option>{/each}</select></label>
        {#each counted as c (c.name)}
          {#if c.recharge}<span class="tag" class:spent={isSpent(c.name)} data-testid="tp-recharge"
                                title={`Recharge ${c.recharge === 6 ? "6" : `${c.recharge}–6`}, rolled at the start of its turn`}>
            {c.name.replace(/\s*\(recharge[^)]*\)/i, "")}: {isSpent(c.name) ? "spent" : "ready"}</span>
          {:else if c.uses}<span class="tag" data-testid="tp-uses">{c.name.replace(/\s*\(\d+\/day[^)]*\)/i, "")}: {c.uses - usedOf(c.name)}/{c.uses} today</span>{/if}
        {/each}
        {#if slotMax.length}<span class="tag" data-testid="tp-slots" title="Spell slots left, by level">slots
          {#each slotMax as [lv, n] (lv)}<span class="slotn">{ordinal(lv)} {slotsLeft(lv, n)}/{n}</span>{/each}</span>{/if}
        <button class="small ghost" onclick={() => rest("short")} data-testid="monster-short-rest"
                title="Recharge actions and uses that come back after a short or long rest">Short rest</button>
        <button class="small ghost" onclick={() => rest("long")} data-testid="monster-long-rest"
                title="Every use, recharge, legendary action and spell slot back, and one level of exhaustion off">Long rest</button>
        {#if showBlock}<button class="small ghost" onclick={reset} data-testid="monster-reset"
                               title="A new day: every use, recharge and legendary action back">Reset uses</button>{/if}
      </div>
    </div>
  {/if}
  {#if attacks.length}
    <div class="stack qa" data-testid="quick-attacks">
      <label class="row small-text">target
        <select bind:value={target} data-testid="qa-target"><option value="">none</option>
          {#each targets as t (t.id)}<option value={String(t.id)}>{t.name}</option>{/each}</select></label>
      {#if target}<select bind:value={cover} aria-label="The target's cover" data-testid="qa-cover">
        {#each ATTACK_COVERS as [v, l]}<option value={v}>{l}</option>{/each}</select>{/if}
      {#each attacks as a}
        <div class="row"><span class="grow">{a.name}</span>
          <button class="small" onclick={() => roll(`d20${signed(a.to_hit)}`, `${token.name}: ${a.name} attack`, "attack", aim(),
                                             { damage: [{ expr: a.damage, ...(a.damage_type ? { type: a.damage_type } : {}),
                                                          ...(a.magical ? { magical: true } : {}) }], ...from() })}
                  data-testid={`qa-atk-${a.slug}`}>{signed(a.to_hit)}</button>
          <button class="small ghost" onclick={() => roll(a.damage, `${token.name}: ${a.name} damage`, "damage", aim(),
                                                   { ...(a.damage_type ? { type: a.damage_type } : {}), ...(a.magical ? { magical: true } : {}) })}
                  data-testid={`qa-dmg-${a.slug}`}>{a.damage}</button></div>
      {/each}
    </div>
  {/if}
  {#if error}<p class="error">{error}</p>{/if}
</div>

<style>
  /* under a wide map the panel lays its parts out in columns, to leave the map its height (T6.10) */
  .tp { font-size: var(--fs-sm); display: grid; grid-template-columns: repeat(auto-fill, minmax(230px, 1fr));
        gap: var(--s2) var(--s4); align-items: start; padding: var(--s3); }
  .tp > .head { grid-column: 1 / -1; }
  .tp > .qa { grid-row: span 3; }
  .tp > .mb { grid-column: 1 / -1; }
  .wrap { flex-wrap: wrap; }
  input[type="number"] { width: 4.5rem; }
  .conds { display: grid; grid-template-columns: 1fr 1fr; }
  .tp-name { font-size: var(--fs-md); }
  .slotn { margin-left: 0.35rem; }
  .tag.fallen, .tag.spent { border-color: var(--blood); color: var(--blood); }
  .art { gap: var(--s2); }
  .timed { gap: var(--s1) var(--s2); }
</style>
