<script lang="ts">
  import { api } from "../lib/api";

  let { campaign, onCreated }: { campaign: number; onCreated: (id: number) => void } = $props();
  const ABIL = ["str", "dex", "con", "int", "wis", "cha"] as const;
  type Opt = { slug: string; name: string };
  let classes = $state<Opt[]>([]);
  let races = $state<Opt[]>([]);
  let raceSlugs = new Set<string>();
  let backgrounds = $state<Opt[]>([]);
  let armors = $state<Opt[]>([]);
  let weapons = $state<Opt[]>([]);
  let skillsList = $state<Opt[]>([]);
  let name = $state("");
  let race = $state("human");
  let background = $state("");
  let cls = $state("fighter");
  let level = $state(1);
  let abilities = $state<Record<string, number>>({ str: 15, dex: 14, con: 13, int: 12, wis: 10, cha: 8 });
  let saves = $state<string[]>([]);
  let skills = $state<string[]>([]);
  let armor = $state("");
  let shield = $state(false);
  let chosenWeapons = $state<string[]>([]);
  let error = $state("");
  // T6.24: the scores typed here are base scores; the server adds the race's bonuses (and any it lets you pick)
  let raceBonus = $state<Record<string, number>>({});
  let raceChoice = $state<{ count: number; from: string[]; amount: number } | null>(null);
  let chosen = $state<string[]>([]);

  const q = (kind: string, extra = "") => api("GET", `/api/campaigns/${campaign}/compendium?kind=${kind}&limit=200${extra}`);
  Promise.all([q("class"), q("race"), q("equipment", "&category=armor"), q("equipment", "&category=weapon"), q("skill"),
               q("subrace"), q("background")])
    .then(([c, r, a, w, s, sr, b]) => { classes = c; raceSlugs = new Set(r.map((x: Opt) => x.slug)); races = [...r, ...sr].sort((x: Opt, y: Opt) => x.name.localeCompare(y.name));
                                         armors = a.filter((x: Opt) => x.slug !== "shield"); backgrounds = b;
                                         weapons = w; skillsList = s; pickClass(); pickRace(); });

  async function pickClass() {
    const c = await api("GET", `/api/campaigns/${campaign}/compendium/class/${cls}`);
    saves = c.data.saves ?? (c.data.saving_throws ?? []).map((s: any) => s.index);
  }

  // a race's bonuses in either shape the data uses: {dex: 2} or the SRD's [{ability_score, bonus}]
  function bonuses(v: any): Record<string, number> {
    if (Array.isArray(v)) return Object.fromEntries(v.map((x: any) => [x.ability_score?.index ?? x.ability_score, x.bonus]));
    return v && typeof v === "object" ? { ...v } : {};
  }
  function options(o: any) {
    if (!o) return null;
    if (Array.isArray(o.from)) return { count: o.choose ?? 1, from: o.from, amount: o.amount ?? 1 };
    const opts = o.from?.options ?? [];
    return { count: o.choose ?? 1, from: opts.map((x: any) => x.ability_score?.index), amount: opts[0]?.bonus ?? 1 };
  }
  async function pickRace() {
    chosen = [];
    const kind = raceSlugs.has(race) ? "race" : "subrace";
    const got = await api("GET", `/api/campaigns/${campaign}/compendium/${kind}/${race}`);
    let total = bonuses(got.data.ability_bonuses), choice = options(got.data.ability_bonus_options);
    const parent = got.data.race?.index ?? got.data.race;
    if (kind === "subrace" && parent) {
      const p = await api("GET", `/api/campaigns/${campaign}/compendium/race/${parent}`);
      for (const [a, n] of Object.entries(bonuses(p.data.ability_bonuses))) total[a] = (total[a] ?? 0) + (n as number);
      choice = choice ?? options(p.data.ability_bonus_options);
    }
    raceBonus = total;
    raceChoice = choice;
  }

  async function create(e: SubmitEvent) {
    e.preventDefault();
    error = "";
    try {
      const sheet = {
        name, race, background, classes: [{ cls, level }], abilities, saves, base_abilities: true,
        bonus_choices: Object.fromEntries(chosen.filter(Boolean).map((a) => [a, raceChoice?.amount ?? 1])),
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
    <label class="field">Race <select bind:value={race} onchange={pickRace} data-testid="nc-race">{#each races as r}<option value={r.slug}>{r.name}</option>{/each}</select></label>
    <label class="field">Class <select bind:value={cls} onchange={pickClass} data-testid="nc-class">{#each classes as c}<option value={c.slug}>{c.name}</option>{/each}</select></label>
    <label class="field">Level <input type="number" min="1" max="20" bind:value={level} style="width:4rem" /></label>
    <label class="field">Background <select bind:value={background} data-testid="nc-background"><option value="">none or my own</option>
      {#each backgrounds as b}<option value={b.slug}>{b.name}</option>{/each}</select></label>
  </div>
  <p class="muted small-text">Type base scores; the race's increases are added for you.</p>
  <div class="row">
    {#each ABIL as a}
      <label class="ab">{a.toUpperCase()} <input type="number" min="1" max="30" bind:value={abilities[a]} data-testid={`nc-${a}`} />
        {#if raceBonus[a] || chosen.includes(a)}<span class="bonus" data-testid={`nc-bonus-${a}`}>+{(raceBonus[a] ?? 0) + (chosen.includes(a) ? raceChoice?.amount ?? 1 : 0)}</span>{/if}</label>
    {/each}
  </div>
  {#if raceChoice}
    <div class="row" data-testid="nc-race-choice">
      <span class="small-text">Also +{raceChoice.amount} to {raceChoice.count === 1 ? "one ability" : `${raceChoice.count} abilities`}:</span>
      {#each Array(raceChoice.count) as _, i}
        <select bind:value={chosen[i]} aria-label={`Racial increase ${i + 1}`} data-testid={`nc-race-choice-${i}`}><option value="">choose</option>
          {#each raceChoice.from as a}<option value={a} disabled={chosen.some((x, j) => j !== i && x === a)}>{a.toUpperCase()}</option>{/each}</select>
      {/each}
    </div>
  {/if}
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
  .bonus { color: var(--verdigris); font-size: 0.85em; margin-left: 2px; }
  .skills { display: grid; grid-template-columns: repeat(auto-fill, minmax(150px, 1fr)); border: 1px solid var(--hairline); border-radius: var(--r-panel); }
</style>
