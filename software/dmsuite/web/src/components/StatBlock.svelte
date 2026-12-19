<script lang="ts">
  import { crLabel, DAMAGE_TYPES, list, mod, signed, text, type AttackDamage, type Roller } from "../lib/fmt";

  let { d, roll }: { d: Record<string, any>; roll: Roller } = $props();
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
  // an attack's damage rides on its attack card, for the log's Damage button (P6-D4)
  const hits = (a: any): AttackDamage[] => list(a.damage).filter((x: any) => x.damage_dice).slice(0, 4)
    .map((x: any) => ({ expr: x.damage_dice, ...(DAMAGE_TYPES.includes(x.damage_type?.index) ? { type: x.damage_type.index } : {}) }));
  const cr = $derived(typeof d.challenge_rating === "number" ? crLabel(d.challenge_rating) : d.challenge_rating);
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
        <button class="ability" onclick={() => roll(`d20${signed(mod(d[a]))}`, `${d.name} ${a.slice(0, 3).toUpperCase()} check`, "check")}>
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

  {#snippet actionList(title: string, items: any[])}
    {#if items.length}
      {#if title}<h4>{title}</h4>{/if}
      {#each items as a}
        <div class="action">
          <p><b><i>{a.name}{a.usage?.times ? ` (${a.usage.times}/${a.usage.type})` : ""}.</i></b> {a.desc}</p>
          <div class="row">
            {#if typeof a.attack_bonus === "number"}
              <button class="mini" data-testid={`attack-${a.name}`}
                      onclick={() => roll(`d20${signed(a.attack_bonus)}`, `${d.name}: ${a.name} attack`, "attack", undefined,
                                          hits(a).length ? { damage: hits(a) } : undefined)}>
                attack {signed(a.attack_bonus)}</button>
            {/if}
            {#each list(a.damage) as dmg}
              {#if dmg.damage_dice}
                <button class="mini" onclick={() => roll(dmg.damage_dice, `${d.name}: ${a.name} ${dmg.damage_type?.name ?? ""} damage`, "damage")}>
                  {dmg.damage_dice} {dmg.damage_type?.name ?? ""}</button>
              {/if}
            {/each}
          </div>
        </div>
      {/each}
    {/if}
  {/snippet}
  {@render actionList("", list(d.special_abilities))}
  {@render actionList("Actions", list(d.actions))}
  {@render actionList("Reactions", list(d.reactions))}
  {@render actionList("Legendary Actions", list(d.legendary_actions))}
</article>

<style>
  .block { border-radius: var(--r-panel); padding: 0.8rem 1rem; box-shadow: var(--shadow-float); }
  h3 { margin: 0; color: var(--rubric); font-variant: small-caps; font-family: var(--serif); font-size: var(--fs-xl); }
  h4 { color: var(--rubric); border-bottom: 1px solid var(--rubric); margin: 0.6rem 0 0.3rem; font-family: var(--serif); font-size: var(--fs-md); }
  .sub { margin: 0; font-style: italic; }
  hr { border: 0; border-top: 2px solid var(--rubric); }
  p { margin: 0.2rem 0; }
  .abilities { display: grid; grid-template-columns: repeat(6, 1fr); gap: 0.25rem; }
  .ability { display: flex; flex-direction: column; align-items: center; padding: 0.2rem; }
  .ability span:first-child { font-weight: 700; }
  .mini { font-size: var(--fs-cap); padding: 0.1rem 0.45rem; margin-left: 0.25rem; }
  .action { margin-bottom: 0.35rem; }
</style>
