<script lang="ts">
  import { list, text, type Roller } from "../lib/fmt";

  let { d, roll }: { d: Record<string, any>; roll: Roller } = $props();
  const level = $derived(d.level === 0 ? `${d.school?.name ?? ""} cantrip` :
                         `Level ${d.level} ${(d.school?.name ?? "").toLowerCase()}`);
  // SRD `damage` is a list of {damage_type, damage_at_slot_level | damage_at_character_level}. Expressions the
  // roller can't take ("4d6 OR 5d6", "1d8 + MOD") are shown as text without a button.
  const rollable = (x: string) => /^[0-9d+\- ]+$/i.test(x.trim());
  const damage = $derived(list(d.damage).map((dm: any) => ({
    type: dm.damage_type?.name ?? "",
    rows: Object.entries(dm.damage_at_slot_level ?? dm.damage_at_character_level ?? {}) as [string, string][],
    byCharLevel: !dm.damage_at_slot_level,
  })));
</script>

<article class="card parchment" data-testid="spellcard">
  <h3>{d.name}</h3>
  <p class="sub">{level}{d.ritual ? " (ritual)" : ""}</p>
  <p><b>Casting Time</b> {d.casting_time ?? "—"}</p>
  <p><b>Range</b> {d.range ?? "—"}</p>
  <p><b>Components</b> {list(d.components).join(", ")}{d.material ? ` (${d.material})` : ""}</p>
  <p><b>Duration</b> {d.concentration ? "Concentration, " : ""}{d.duration ?? "—"}</p>
  {#if list(d.classes).length}<p class="muted"><b>Classes</b> {list(d.classes).map((c: any) => c.name).join(", ")}</p>{/if}
  {#each text(d.desc) as para}<p>{para}</p>{/each}
  {#if text(d.higher_level).length}<p><b><i>At Higher Levels.</i></b> {text(d.higher_level).join(" ")}</p>{/if}
  {#each damage as dm}
    <p class="muted">{dm.type} damage by {dm.byCharLevel ? "character" : "slot"} level</p>
    <div class="row">
      {#each dm.rows as [lvl, dice]}
        {#if rollable(String(dice))}
          <button class="mini" data-testid={`spell-dmg-${lvl}`}
                  onclick={() => roll(String(dice), `${d.name} (level ${lvl}) ${dm.type}`, "spell")}>{lvl}: {dice}</button>
        {:else}
          <span class="mini">{lvl}: {dice}</span>
        {/if}
      {/each}
    </div>
  {/each}
</article>

<style>
  .card { border-radius: var(--r-panel); padding: 0.8rem 1rem; box-shadow: var(--shadow-float); }
  h3 { margin: 0; color: var(--rubric); font-family: var(--serif); font-size: var(--fs-xl); }
  .sub { margin: 0 0 0.4rem; font-style: italic; }
  p { margin: 0.25rem 0; }
  .mini { font-size: var(--fs-cap); padding: 0.1rem 0.45rem; }
</style>
