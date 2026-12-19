<script lang="ts">
  import { list, text, type Roller } from "../lib/fmt";
  import StatBlock from "./StatBlock.svelte";
  import SpellCard from "./SpellCard.svelte";

  let { entry, roll, campaign }: { entry: { kind: string; source: string; data: Record<string, any> }; roll: Roller;
                                   campaign?: number } = $props();
  const d = $derived(entry.data);
</script>

{#if entry.kind === "monster"}
  <StatBlock {d} {roll} {campaign} />
{:else if entry.kind === "spell"}
  <SpellCard {d} {roll} />
{:else}
  <article class="card parchment" data-testid="entrycard">
    <h3>{d.name}</h3>
    <p class="sub">{entry.kind}{d.equipment_category ? ` · ${d.equipment_category.name}` : ""}{d.rarity?.name ? ` · ${d.rarity.name}` : ""}</p>
    {#if d.cost}<p><b>Cost</b> {d.cost.quantity} {d.cost.unit}</p>{/if}
    {#if d.weight !== undefined}<p><b>Weight</b> {d.weight} lb.</p>{/if}
    {#if d.armor_class && typeof d.armor_class === "object" && !Array.isArray(d.armor_class)}
      <p><b>Armor Class</b> {d.armor_class.base}{d.armor_class.dex_bonus ? " + Dex" : ""}{d.armor_class.max_bonus ? ` (max ${d.armor_class.max_bonus})` : ""}</p>
    {/if}
    {#if d.damage?.damage_dice}
      <p><b>Damage</b> {d.damage.damage_dice} {d.damage.damage_type?.name ?? ""}
        <button class="mini" onclick={() => roll(d.damage.damage_dice, `${d.name} damage`, "damage")}>roll</button></p>
    {/if}
    {#if list(d.properties).length}<p><b>Properties</b> {list(d.properties).map((p: any) => p.name).join(", ")}</p>{/if}
    {#each text(d.desc) as para}<p>{para}</p>{/each}
  </article>
{/if}
<p class="source">Source: {entry.source}</p>

<style>
  .card { border-radius: var(--r-panel); padding: 0.8rem 1rem; box-shadow: var(--shadow-float); }
  h3 { margin: 0; color: var(--rubric); font-family: var(--serif); font-size: var(--fs-xl); }
  .sub { margin: 0 0 0.4rem; font-style: italic; }
  p { margin: 0.25rem 0; }
  .mini { font-size: var(--fs-cap); padding: 0.1rem 0.45rem; }
  .source { font-size: 0.75rem; color: var(--muted); }
</style>
