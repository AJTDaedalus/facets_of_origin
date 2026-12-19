<script lang="ts">
  import { api } from "../lib/api";

  let { campaign, onCreated }: { campaign: number; onCreated: (id: number) => void } = $props();
  const ABIL = ["str", "dex", "con", "int", "wis", "cha"] as const;
  type Opt = { slug: string; name: string };
  let classes = $state<Opt[]>([]);
  let races = $state<Opt[]>([]);
  let armors = $state<Opt[]>([]);
  let weapons = $state<Opt[]>([]);
  let skillsList = $state<Opt[]>([]);
  let name = $state("");
  let race = $state("human");
  let cls = $state("fighter");
  let level = $state(1);
  let abilities = $state<Record<string, number>>({ str: 15, dex: 14, con: 13, int: 12, wis: 10, cha: 8 });
  let saves = $state<string[]>([]);
  let skills = $state<string[]>([]);
  let armor = $state("");
  let shield = $state(false);
  let chosenWeapons = $state<string[]>([]);
  let error = $state("");

  const q = (kind: string, extra = "") => api("GET", `/api/campaigns/${campaign}/compendium?kind=${kind}&limit=200${extra}`);
  Promise.all([q("class"), q("race"), q("equipment", "&category=armor"), q("equipment", "&category=weapon"), q("skill")])
    .then(([c, r, a, w, s]) => { classes = c; races = r; armors = a.filter((x: Opt) => x.slug !== "shield");
                                  weapons = w; skillsList = s; pickClass(); });

  async function pickClass() {
    const c = await api("GET", `/api/campaigns/${campaign}/compendium/class/${cls}`);
    saves = (c.data.saving_throws ?? []).map((s: any) => s.index);
  }

  async function create(e: SubmitEvent) {
    e.preventDefault();
    error = "";
    try {
      const sheet = {
        name, race, classes: [{ cls, level }], abilities, saves,
        skills: Object.fromEntries(skills.map((s) => [s, "proficient"])),
        armor: armor || null, shield, weapons: chosenWeapons.map((slug) => ({ slug, proficient: true })),
      };
      const c = await api("POST", `/api/campaigns/${campaign}/characters`, sheet);
      onCreated(c.id);
    } catch (err) { error = (err as Error).message; }
  }
</script>

<form class="panel stack" onsubmit={create}>
  <h3>New character</h3>
  <div class="row">
    <label class="field">Name <input bind:value={name} data-testid="nc-name" /></label>
    <label class="field">Race <select bind:value={race} data-testid="nc-race">{#each races as r}<option value={r.slug}>{r.name}</option>{/each}</select></label>
    <label class="field">Class <select bind:value={cls} onchange={pickClass} data-testid="nc-class">{#each classes as c}<option value={c.slug}>{c.name}</option>{/each}</select></label>
    <label class="field">Level <input type="number" min="1" max="20" bind:value={level} style="width:4rem" /></label>
  </div>
  <div class="row">
    {#each ABIL as a}
      <label class="ab">{a.toUpperCase()} <input type="number" min="1" max="30" bind:value={abilities[a]} data-testid={`nc-${a}`} /></label>
    {/each}
  </div>
  <div class="row">
    <label class="field">Armour <select bind:value={armor} data-testid="nc-armor"><option value="">no armour</option>
      {#each armors as a}<option value={a.slug}>{a.name}</option>{/each}</select></label>
    <label class="row"><input type="checkbox" bind:checked={shield} data-testid="nc-shield" /> shield</label>
    <label class="field">Weapons <select multiple bind:value={chosenWeapons} size="4" data-testid="nc-weapons">
      {#each weapons as w}<option value={w.slug}>{w.name}</option>{/each}</select></label>
  </div>
  <fieldset class="skills"><legend>Skill proficiencies</legend>
    {#each skillsList as s}<label><input type="checkbox" value={s.slug} bind:group={skills} data-testid={`nc-skill-${s.slug}`} /> {s.name}</label>{/each}
  </fieldset>
  <button class="primary" data-testid="nc-create">Create</button>
  {#if error}<p class="error">{error}</p>{/if}
</form>

<style>
  .ab input { width: 3.5rem; }
  .skills { display: grid; grid-template-columns: repeat(auto-fill, minmax(150px, 1fr)); border: 1px solid var(--hairline); border-radius: var(--r-panel); }
</style>
