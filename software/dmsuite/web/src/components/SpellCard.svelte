<script lang="ts">
  import { list, text, type Roller } from "../lib/fmt";

  let { d, roll }: { d: Record<string, any>; roll: Roller } = $props();
  const level = $derived(d.level === 0 ? `${d.school?.name ?? ""} cantrip` :
                         `Level ${d.level} ${(d.school?.name ?? "").toLowerCase()}`);
  const slotDamage = $derived(Object.entries(d.damage?.damage_at_slot_level ?? d.damage?.damage_at_character_level ?? {}));
</script>

<article class="card" data-testid="spellcard">
  <h3>{d.name}</h3>
  <p class="sub">{level}{d.ritual ? " (ritual)" : ""}</p>
  <p><b>Casting Time</b> {d.casting_time ?? "—"}</p>
  <p><b>Range</b> {d.range ?? "—"}</p>
  <p><b>Components</b> {list(d.components).join(", ")}{d.material ? ` (${d.material})` : ""}</p>
  <p><b>Duration</b> {d.concentration ? "Concentration, " : ""}{d.duration ?? "—"}</p>
  {#if list(d.classes).length}<p class="muted"><b>Classes</b> {list(d.classes).map((c: any) => c.name).join(", ")}</p>{/if}
  {#each text(d.desc) as para}<p>{para}</p>{/each}
  {#if text(d.higher_level).length}<p><b><i>At Higher Levels.</i></b> {text(d.higher_level).join(" ")}</p>{/if}
  {#if slotDamage.length}
    <div class="row">
      {#each slotDamage as [lvl, dice]}
        <button class="mini" onclick={() => roll(String(dice), `${d.name} (${lvl})`)}>{lvl}: {dice}</button>
      {/each}
    </div>
  {/if}
</article>

<style>
  .card { background: #eef0f6; color: #1c2030; border-radius: 6px; padding: 0.8rem 1rem; }
  h3 { margin: 0; color: #283a7a; }
  .sub { margin: 0 0 0.4rem; font-style: italic; }
  p { margin: 0.25rem 0; }
  .muted { color: #555b70; }
  .mini { font-size: 0.75rem; padding: 0.1rem 0.45rem; }
</style>
