<script lang="ts">
  import { api, ApiError } from "../lib/api";
  import { crLabel, DAMAGE_TYPES, list, mod, ordinal, signed, text, type AttackDamage, type LiveBlock, type Roller } from "../lib/fmt";
  import SpellCard from "./SpellCard.svelte";

  let { d, roll, campaign, live }: { d: Record<string, any>; roll: Roller; campaign?: number; live?: LiveBlock } = $props();
  const abilities = ["strength", "dexterity", "constitution", "intelligence", "wisdom", "charisma"];
  const ac = $derived(list(d.armor_class).map((a: any) => `${a.value}${a.type ? ` (${a.type})` : ""}`).join(", ")
                      || (typeof d.armor_class === "number" ? String(d.armor_class) : "—"));
  const speed = $derived(Object.entries(d.speed ?? {}).map(([k, v]) => (k === "walk" ? v : `${k} ${v}`)).join(", "));
  const saves = $derived(list(d.proficiencies).filter((p: any) => p.proficiency?.name?.startsWith("Saving Throw"))
                         .map((p: any) => `${p.proficiency.name.replace("Saving Throw: ", "")} ${signed(p.value)}`));
  const skills = $derived(list(d.proficiencies).filter((p: any) => p.proficiency?.name?.startsWith("Skill"))
                          .map((p: any) => `${p.proficiency.name.replace("Skill: ", "")} ${signed(p.value)}`));
  const senses = $derived(Object.entries(d.senses ?? {}).map(([k, v]) => `${k.replace(/_/g, " ")} ${v}`).join(", "));
  const names = (xs: unknown) => list(xs).map((x: any) => (typeof x === "string" ? x : x.name)).join(", ");
  const magical = $derived(!!live?.features.magical);
  // an attack's damage rides on its attack card, for the log's Damage button (P6-D4)
  const hits = (a: any): AttackDamage[] => list(a.damage).filter((x: any) => x.damage_dice).slice(0, 4)
    .map((x: any) => ({ expr: x.damage_dice, ...(DAMAGE_TYPES.includes(x.damage_type?.index) ? { type: x.damage_type.index } : {}),
                        ...(magical ? { magical: true } : {}) }));
  const cr = $derived(typeof d.challenge_rating === "number" ? crLabel(d.challenge_rating) : d.challenge_rating);
  // a recharge range from the data, or from a pack's name ("Recharge 5-6"): shown in both views (T6.28)
  const rechargeOf = (a: any): number | null => {
    const u = a.usage;
    if (u && String(u.type ?? "").startsWith("recharge on roll") && typeof u.min_value === "number") return u.min_value;
    return null;
  };
  const range = (n: number) => (n === 6 ? "6" : `${n}–6`);
  const usageLabel = (a: any): string => {
    const r = rechargeOf(a);
    if (r) return ` (Recharge ${range(r)})`;
    if (a.usage?.type === "recharge after rest") return " (Recharges after a Short or Long Rest)";
    return a.usage?.times ? ` (${a.usage.times}/${a.usage.type})` : "";
  };
  const feat = (name: string) => live?.features.actions?.[name];
  const used = (name: string) => Number(live?.state.used?.[name] ?? 0);
  const spent = (name: string) => (live?.state.spent ?? []).includes(name);
  const poolLeft = $derived(live ? live.features.legendary - Number(live.state.legendary ?? 0) : 0);
  // lair actions a pack carries (A13): a list of {name, desc}, of strings, or one string
  const lair = $derived.by(() => {
    const raw = typeof d.lair_actions === "string" ? [d.lair_actions] : list(d.lair_actions);
    return raw.map((x: any) => (typeof x === "string" ? { name: "", desc: x } : { name: x?.name ?? "", desc: x?.desc ?? "" }))
              .filter((x: any) => x.name || x.desc);
  });
  // an attack from an action that's counted (a recharge, uses a day, a legendary action) names it, and the
  // server spends it before rolling, or refuses (T6.46)
  const counted = (key: string) => { const f = feat(key); return !!f && (!!f.recharge || !!f.uses || f.section === "legendary"); };
  const atk = (a: any, key: string = a.name) => roll(`d20${signed(a.attack_bonus)}`, `${live?.who ?? d.name}: ${a.name} attack`, "attack", live?.target(),
                               { ...(hits(a).length ? { damage: hits(a) } : {}), ...(live ? { by: live.by } : {}),
                                 ...(live && counted(key) ? { action: key } : {}),
                                 ...(live?.target() !== undefined && live?.cover?.() ? { cover: live.cover() } : {}) });
  // a counted action that can't be used now: spent, out of uses, or more than the legendary pool has left
  const cantUse = (a: any, key: string) => { const f = feat(key);
    if (!live || !f) return false;
    if (f.section === "legendary") return f.cost > poolLeft || !!live.noLegendary;
    if (f.recharge) return spent(a.name);
    return !!f.uses && used(a.name) >= f.uses; };
  // a multiattack is one button: each attack in turn, against the one target (T6.26)
  let rolling = $state(false);
  async function multi() {
    rolling = true;
    try {
      for (const n of list(live?.features.multiattack)) {
        const a = list(d.actions).find((x: any) => x.name === n);
        if (a && typeof a.attack_bonus === "number") await atk(a);
      }
    } finally { rolling = false; }
  }
  // a legendary action's own key, so one named like an action (a unicorn's Hooves) keeps its cost (review M6)
  const keyOf = (a: any, legendary: boolean) => (legendary ? `legendary:${a.name}` : a.name);
  function save(a: any, key: string) {
    const s = feat(key)?.save;
    if (!s || !live) return;
    live.askSave({ ...s, label: `${live.who}: ${a.name.replace(/\s*\(costs? \d actions?\)/i, "")}`, source: { token: live.by, action: key } });
  }
  // a spell in a spellcasting trait opens its card here (T6.28)
  let spellOpen = $state<string | null>(null);
  let spell = $state<Record<string, any> | null>(null);
  const slugOf = (sp: any) => String(sp.url ?? "").replace(/\/+$/, "").split("/").pop()
    || String(sp.name).toLowerCase().replace(/[^a-z0-9]+/g, "-");
  async function openSpell(sp: any) {
    const slug = slugOf(sp);
    if (spellOpen === slug) { spellOpen = null; return; }
    spellOpen = slug;
    spell = null;
    try {
      const e: any = await api("GET", campaign ? `/api/campaigns/${campaign}/compendium/spell/${slug}` : `/api/compendium/spell/${slug}`);
      if (spellOpen === slug) spell = e.data;
    } catch { if (spellOpen === slug) spell = { name: sp.name, desc: ["This spell isn't in the compendium."] }; }
  }
  const tid = (s: string) => s.replace(/\s+/g, "-");
  // spell slots (T6.63): pips by level, a cast button on each slotted spell, and the level to cast it at
  const slots = $derived(Object.entries(live?.features.slots ?? {}).map(([lv, n]) => ({ lv: Number(lv), n: Number(n) })));
  const slotsUsed = (lv: number) => Number(live?.state.slots?.[String(lv)] ?? 0);
  // one "cast at" pick for the block: each spell at its own level, or upcast to the level picked when that's higher
  let upcast = $state(0);
  const castLevel = (base: number) => Math.max(base, upcast);
  const slotsLeft = (lv: number) => (slots.find((s) => s.lv === lv)?.n ?? 0) - slotsUsed(lv);

  // Cast (T6.63, T6.71): the block's one way to cast. It resolves the spell at the slot level picked and spends that
  // slot, or the counted use; a refused one rolls nothing. A spell attack rolls against the targeted token as the
  // monster, so players see the verdict only. A save spell opens the group save filled in, and spends when it's asked
  const FULL: Record<string, string> = { str: "strength", dex: "dexterity", con: "constitution", int: "intelligence",
                                         wis: "wisdom", cha: "charisma" };
  let castNote = $state("");
  let castingSpell = false;
  async function castSpell(a: any, sp: any) {
    if (!live || castingSpell) return;
    castingSpell = true;
    try { await castNow(a, sp, live); } finally { castingSpell = false; }
  }
  async function castNow(a: any, sp: any, live: LiveBlock) {
    castNote = "";
    const sc = a.spellcasting ?? {};
    const key = `spell:${sp.name}`;
    const f = live.features.spells?.[key];
    const slot: number | undefined = f?.slot ? castLevel(f.level) : undefined;
    const costs = !!slot || !!f?.uses;
    const spend = async () => !costs || await live.act("use", key, slot);          // refused: nothing is rolled
    // what the spell does comes from the server's spell table, the same one a sheet's cast uses (review R13)
    let does: any;
    try {
      does = (await api("GET", `/api/campaigns/${campaign}/compendium/spell/${slugOf(sp)}?caster=${Number(sc.level ?? 1)}${slot ? `&slot=${slot}` : ""}`) as any).cast;
    } catch (e) {
      if (!(e instanceof ApiError && e.status === 404)) castNote = `${sp.name} wasn't cast: ${(e as Error).message}`;
      else if (await spend()) castNote = `${sp.name} isn't in the compendium, so nothing is rolled.`;
      return;
    }
    const m = sc.ability?.index && typeof d[FULL[sc.ability.index]] === "number" ? mod(d[FULL[sc.ability.index]]) : 0;
    const filled = (x: unknown) => String(x ?? "").replace(/\s+/g, "").replace(/\+?MOD/i, m ? signed(m) : "");
    // every type of damage it deals, each with its own dice (review R18)
    const parts = list(does.parts).map((p: any) => ({ expr: filled(p.expr), type: DAMAGE_TYPES.includes(p.type) ? p.type as string : undefined }))
      .filter((p) => /^[0-9d+\-]+$/i.test(p.expr));
    const ok = parts.length > 0;
    const burn = async () => {
      for (const p of parts)
        await roll(p.expr, `${label} damage`, "damage", live.target(), { ...(p.type ? { type: p.type } : {}), magical: true, by: live.by });
    };
    const label = `${live.who}: ${sp.name}`;
    const asks = !!does.save && typeof sc.dc === "number";
    const apart = asks && does.now === "apart" && ok;      // damage the save doesn't touch is its own card
    // a save's slot or use goes with the asking; everything else spends here, even a spell that rolls nothing
    if ((!asks || apart) && !await spend()) return;
    if (does.now === "attack" && typeof sc.modifier === "number") {
      for (let i = 1; i <= does.count; i++)
        await roll(`d20${signed(sc.modifier)}`, does.count > 1 ? `${label}, ${i} of ${does.count}` : label, "attack", live.target(),
                   { ...(ok ? { damage: parts.map((p) => ({ ...p, magical: true })) } : {}), by: live.by });
    } else if (asks) {
      if (apart) await burn();
      live.askSave({ ability: does.save, dc: sc.dc, label, half: does.half, magical: true,
                     ...(ok && !apart ? { dice: parts[0].expr, type: parts[0].type, more: parts.slice(1).map((p) => ({ dice: p.expr, type: p.type })) } : {}),
                     ...(costs && !apart ? { source: { token: live.by, action: key, ...(slot ? { slot } : {}) } } : {}) });
    } else if (does.now === "damage" && ok) {
      await burn();
    } else if (["heal", "temp", "pool"].includes(does.now) && ok) {
      await roll(parts[0].expr, `${label}, hit points`, "spell");
    } else if (!does.later) castNote = `${sp.name} has nothing to roll.`;
    if (does.later) {
      const says = (l: any) => `${filled(l.expr)}${l.type ? ` ${l.type}` : ""}${l.save
        ? `, DC ${l.dc ?? sc.dc} ${String(l.save).toUpperCase()} save${l.half ? " for half" : ""}` : ""}, when ${l.when}`;
      castNote = `${sp.name}, later: ${[does.later, ...list(does.later.also)].map(says).join("; ")}.`;
    }
  }
</script>

<article class="block parchment" data-testid="statblock">
  <h3>{d.name}</h3>
  <p class="sub">{d.size} {d.type}{d.subtype ? ` (${d.subtype})` : ""}{d.alignment ? `, ${d.alignment}` : ""}</p>
  <hr />
  <p><b>Armor Class</b> {ac}</p>
  <p><b>Hit Points</b> {d.hit_points ?? "—"}{d.hit_dice ? ` (${d.hit_points_roll ?? d.hit_dice})` : ""}
    {#if d.hit_points_roll}<button class="mini" onclick={() => roll(d.hit_points_roll, `${d.name} HP`)}>roll</button>{/if}</p>
  {#if speed}<p><b>Speed</b> {speed}</p>{/if}
  <hr />
  <div class="abilities">
    {#each abilities as a}
      {#if typeof d[a] === "number"}
        <button class="ability" onclick={() => roll(`d20${signed(mod(d[a]))}`, `${live?.who ?? d.name} ${a.slice(0, 3).toUpperCase()} check`, "check")}>
          <span>{a.slice(0, 3).toUpperCase()}</span><span>{d[a]} ({signed(mod(d[a]))})</span>
        </button>
      {/if}
    {/each}
  </div>
  <hr />
  {#if saves.length}<p><b>Saving Throws</b> {saves.join(", ")}</p>{/if}
  {#if skills.length}<p><b>Skills</b> {skills.join(", ")}</p>{/if}
  {#if list(d.damage_vulnerabilities).length}<p><b>Damage Vulnerabilities</b> {names(d.damage_vulnerabilities)}</p>{/if}
  {#if list(d.damage_resistances).length}<p><b>Damage Resistances</b> {names(d.damage_resistances)}</p>{/if}
  {#if list(d.damage_immunities).length}<p><b>Damage Immunities</b> {names(d.damage_immunities)}</p>{/if}
  {#if list(d.condition_immunities).length}<p><b>Condition Immunities</b> {names(d.condition_immunities)}</p>{/if}
  {#if senses}<p><b>Senses</b> {senses}</p>{/if}
  {#if d.languages !== undefined}<p><b>Languages</b> {d.languages || "—"}</p>{/if}
  {#if cr !== undefined}<p><b>Challenge</b> {cr}{d.xp !== undefined ? ` (${d.xp} XP)` : ""}</p>{/if}
  {#each text(d.desc) as para}<p>{para}</p>{/each}

  {#snippet actionList(title: string, items: any[], legendary = false)}
    {#if items.length}
      {#if title}<h4>{title}
        {#if legendary && live}<span class="pool" data-testid="legendary-pool">{poolLeft} of {live.features.legendary} left this round</span>{/if}</h4>{/if}
      {#each items as a}
        {@const key = keyOf(a, legendary)}
        {@const f = feat(key)}
        <div class="action" data-testid="sb-action" data-name={a.name}>
          <p><b><i>{a.name}{usageLabel(a)}.</i></b> {a.desc}</p>
          {#if live && a.spellcasting?.slots && slots.length}
            <div class="slots" data-testid="sb-slots">
              {#each slots as s (s.lv)}
                <span class="slot-row" data-testid={`slots-${s.lv}`} title={`${s.n - slotsUsed(s.lv)} of ${s.n} ${ordinal(s.lv)}-level slots left`}>
                  <span class="small-text">{ordinal(s.lv)}</span>
                  {#each Array.from({ length: s.n }, (_, i) => i < s.n - slotsUsed(s.lv)) as on}<span class="pip" class:on aria-hidden="true"></span>{/each}
                  <span class="visually-hidden">{s.n - slotsUsed(s.lv)} of {s.n} left</span>
                  {#if slotsUsed(s.lv) > 0}<button class="mini ghost" onclick={() => live.act("undo", `slot:${s.lv}`)}
                    aria-label={`Give back a ${ordinal(s.lv)}-level slot`} data-testid={`slot-undo-${s.lv}`}>undo</button>{/if}
                </span>
              {/each}
              <label class="slot-row small-text castat">cast at
                <select class="mini-select" bind:value={upcast} data-testid="cast-level" aria-label="Level to cast slotted spells at">
                  <option value={0}>its level</option>
                  {#each slots as s (s.lv)}<option value={s.lv}>{ordinal(s.lv)} or its level</option>{/each}</select></label>
            </div>
          {/if}
          {#if a.spellcasting && list(a.spellcasting.spells).length}
            <div class="spells" data-testid="sb-spells">
              {#each list(a.spellcasting.spells) as sp}
                {@const key = `spell:${sp.name}`}
                {@const n = live?.features.spells?.[key]?.uses}
                <span class="spell">
                  <button class="link" onclick={() => openSpell(sp)} data-testid={`spell-${slugOf(sp)}`}
                          aria-expanded={spellOpen === slugOf(sp)}>{sp.name}</button>
                  {#if live && campaign}
                    {@const sf = live.features.spells?.[key]}
                    {@const lv = sf?.slot ? castLevel(sf.level) : 0}
                    {@const none = lv ? (slotsLeft(lv) <= 0 ? `No ${ordinal(lv)}-level slots left` : "") : n && used(sp.name) >= n ? "No uses left today" : ""}
                    <button class="mini ghost" disabled={!!none} onclick={() => castSpell(a, sp)}
                            title={none || (lv ? `Cast with a ${ordinal(lv)}-level slot` : "Cast")}
                            aria-label={`Cast ${sp.name}${lv ? ` with a ${ordinal(lv)}-level slot` : ""}`}
                            data-testid={`sb-cast-${slugOf(sp)}`}>cast{lv > (sf?.level ?? 0) ? ` (${ordinal(lv)})` : ""}</button>
                    {#if n}
                      <span class="muted small-text" data-testid={`uses-${tid(key)}`}>{n - used(sp.name)}/{n}</span>
                      {#if used(sp.name) > 0}<button class="mini ghost" onclick={() => live.act("undo", key)}
                              aria-label={`Give back a use of ${sp.name}`}>undo</button>{/if}
                    {/if}
                  {/if}
                </span>
              {/each}
            </div>
            {#if castNote}<p class="muted small-text" data-testid="sb-cast-note">{castNote}</p>{/if}
            {#if spellOpen && list(a.spellcasting.spells).some((sp: any) => slugOf(sp) === spellOpen)}
              {#if spell}<div class="inset"><SpellCard d={spell} {roll} /></div>{:else}<p class="muted small-text">Loading the spell…</p>{/if}
            {/if}
          {/if}
          <div class="row wrap">
            {#if live && f?.recharge}
              <button class="mini tag-btn" class:bad={spent(a.name)} data-testid={`recharge-${tid(a.name)}`}
                      title={spent(a.name) ? "Spent: mark it recharged" : "Ready: mark it spent"}
                      onclick={() => live.act(spent(a.name) ? "undo" : "use", a.name)}>{spent(a.name) ? "spent" : "ready"}</button>
            {/if}
            {#if live && f?.uses && !f?.recharge && !legendary}
              <span class="small-text" data-testid={`uses-${tid(a.name)}`}>{f.uses - used(a.name)} of {f.uses} left</span>
              <button class="mini" disabled={used(a.name) >= f.uses} onclick={() => live.act("use", a.name)} data-testid={`use-${tid(a.name)}`}>use</button>
              {#if used(a.name) > 0}<button class="mini ghost" onclick={() => live.act("undo", a.name)} aria-label={`Give back a use of ${a.name}`}>undo</button>{/if}
            {/if}
            {#if live && legendary && f}
              <span class="small-text muted">costs {f.cost}</span>
              <button class="mini" disabled={f.cost > poolLeft || !!live.noLegendary} title={live.noLegendary ?? ""}
                      onclick={() => live.act("use", key)}
                      data-testid={`legendary-use-${tid(a.name)}`}>use</button>
            {/if}
            {#if live && a.name === "Multiattack" && list(live.features.multiattack).length}
              <button class="mini" disabled={rolling} onclick={multi} data-testid="multiattack">
                attack: {list(live.features.multiattack).join(", ")}</button>
            {/if}
            {#if typeof a.attack_bonus === "number"}
              <button class="mini" data-testid={`attack-${a.name}`} onclick={() => atk(a, key)} disabled={cantUse(a, key)}
                      title={cantUse(a, key) ? "Spent or used up: see its button" : ""}>attack {signed(a.attack_bonus)}</button>
            {/if}
            {#each list(a.damage) as dmg}
              {#if dmg.damage_dice}
                <button class="mini" onclick={() => roll(dmg.damage_dice, `${live?.who ?? d.name}: ${a.name} ${dmg.damage_type?.name ?? ""} damage`, "damage",
                                                         live?.target(), live ? { ...(DAMAGE_TYPES.includes(dmg.damage_type?.index) ? { type: dmg.damage_type.index } : {}),
                                                                                  ...(magical ? { magical: true } : {}), by: live.by } : undefined)}>
                  {dmg.damage_dice} {dmg.damage_type?.name ?? ""}</button>
              {/if}
            {/each}
            {#if live && f?.save}
              <button class="mini" onclick={() => save(a, key)} data-testid={`save-${tid(a.name)}`}
                      title={legendary && live.noLegendary ? live.noLegendary : ""}
                      disabled={!!f.recharge && spent(a.name) || legendary && (f.cost > poolLeft || !!live.noLegendary)}>
                {f.save.ability.toUpperCase()} {f.save.dc} save…</button>
            {/if}
          </div>
        </div>
      {/each}
    {/if}
  {/snippet}
  {@render actionList("", list(d.special_abilities))}
  {@render actionList("Actions", list(d.actions))}
  {@render actionList("Reactions", list(d.reactions))}
  {@render actionList("Legendary Actions", list(d.legendary_actions), true)}
  {#if lair.length}
    <h4>Lair Actions</h4>
    <div data-testid="sb-lair">{#each lair as l}<p>{#if l.name}<b><i>{l.name}.</i></b>{" "}{/if}{l.desc}</p>{/each}</div>
  {/if}
</article>

<style>
  .block { border-radius: var(--r-panel); padding: 0.8rem 1rem; box-shadow: var(--shadow-float); }
  h3 { margin: 0; color: var(--rubric); font-variant: small-caps; font-family: var(--serif); font-size: var(--fs-xl); }
  h4 { color: var(--rubric); border-bottom: 1px solid var(--rubric); margin: 0.6rem 0 0.3rem; font-family: var(--serif); font-size: var(--fs-md);
       display: flex; justify-content: space-between; align-items: baseline; gap: var(--s2); flex-wrap: wrap; }
  .pool { font-family: var(--sans, inherit); font-size: var(--fs-cap); font-weight: 400; }
  .sub { margin: 0; font-style: italic; }
  hr { border: 0; border-top: 2px solid var(--rubric); }
  p { margin: 0.2rem 0; }
  .abilities { display: grid; grid-template-columns: repeat(6, 1fr); gap: 0.25rem; }
  .ability { display: flex; flex-direction: column; align-items: center; padding: 0.2rem; }
  .ability span:first-child { font-weight: 700; }
  .mini { font-size: var(--fs-cap); padding: 0.1rem 0.45rem; margin-left: 0.25rem; }
  .tag-btn.bad { border-color: var(--blood); color: var(--blood); }
  .action { margin-bottom: 0.35rem; }
  .wrap { flex-wrap: wrap; gap: 0.2rem; }
  .spells { display: flex; flex-wrap: wrap; gap: 0.15rem 0.6rem; margin: 0.2rem 0; }
  .spell { white-space: nowrap; }
  .slots { display: flex; flex-wrap: wrap; gap: 0.15rem 0.8rem; margin: 0.25rem 0; }
  .slot-row { display: inline-flex; align-items: center; gap: 0.2rem; white-space: nowrap; }
  .pip { width: 0.6rem; height: 0.6rem; border-radius: 50%; border: 1px solid var(--rubric); display: inline-block; }
  .pip.on { background: var(--rubric); }
  .castat { color: var(--parch-ink); }
  .mini-select { font-size: var(--fs-cap); padding: 0 0.2rem; min-height: 0; color: var(--parch-ink);
                 background: transparent; border-color: var(--parch-muted); }
  .link { background: none; border: 0; padding: 0; color: var(--rubric); text-decoration: underline; cursor: pointer; font: inherit; }
  .inset { margin: 0.3rem 0; }
</style>
