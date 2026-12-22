<script lang="ts">
  // A new character (TASKS T1.6, T7.13): the picks on the left, and what they come to from the server, which
  // works them out with the same rules the saved sheet uses. The notes advise; nothing here refuses a pick.
  import { api } from "../lib/api";
  import { signed } from "../lib/fmt";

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

  // how the scores are made (T7.13): the standard array placed by hand, 27 points, or typed in (rolled, say)
  const ARRAY = [15, 14, 13, 12, 10, 8];
  let method = $state<"array" | "points" | "own">("array");
  let seen = $state<any>(null);                 // the server's preview of this character
  let previewError = $state("");
  function setMethod() {
    const best = [...ABIL].sort((a, b) => abilities[b] - abilities[a]);      // keep the order the player gave them
    if (method === "array") abilities = Object.fromEntries(best.map((a, i) => [a, ARRAY[i]]));
    else if (method === "points") abilities = Object.fromEntries(ABIL.map((a) => [a, Math.min(15, Math.max(8, abilities[a]))]));
  }
  // the array's numbers are each used once, so picking one swaps it with the ability that had it
  function place(a: string, n: number) {
    const other = ABIL.find((x) => x !== a && abilities[x] === n);
    abilities = { ...abilities, ...(other ? { [other]: abilities[a] } : {}), [a]: n };
  }
  const rule = $derived(seen?.skill_choice ?? null);
  const granted = $derived<string[]>(seen?.granted_skills ?? []);
  const extra = $derived<number>(seen?.race_skills ?? 0);       // a half-elf's two, from any skill
  const picked = $derived(skills.filter((s) => !granted.includes(s)).length);
  const listed = $derived(rule ? skillsList.filter((s) => extra || rule.from.includes(s.slug) || skills.includes(s.slug) || granted.includes(s.slug)) : skillsList);
  let allSkills = $state(false);
  const proficient = (slug: string) => seen?.proficient?.[slug] ?? true;

  function sheetOf() {
    return {
      name, race, background, classes: [{ cls, level: Number(level) || 1 }], abilities, saves, base_abilities: true,
      bonus_choices: Object.fromEntries(chosen.filter(Boolean).map((a) => [a, raceChoice?.amount ?? 1])),
      skills: Object.fromEntries(skills.map((s) => [s, "proficient"])),
      armor: armor || null, shield, weapons: chosenWeapons.map((slug) => ({ slug, proficient: trained || proficient(slug) })),
    };
  }
  let trained = $state(false);                  // proficient from something the data doesn't say: a trait, a feat, the GM
  let ready = $state(false);
  let asked = 0;
  async function look(again = true) {
    const mine = ++asked;
    const body: any = sheetOf();
    if (Object.keys(body.bonus_choices).length !== (raceChoice?.count ?? 0)) body.bonus_choices = {};     // still choosing
    try { const got = await api("POST", `/api/campaigns/${campaign}/characters/preview`, body);
          if (mine !== asked) return;
          seen = got; previewError = "";
          // the class or race changed what a picked weapon is, so the attacks above were worked out with the old answer
          if (again && body.weapons.some((w: any) => w.proficient !== (trained || proficient(w.slug)))) await look(false); }
    catch (e) { if (mine === asked) previewError = (e as Error).message; }
  }
  $effect(() => {
    JSON.stringify([race, background, cls, level, abilities, saves, chosen, raceChoice, skills, armor, shield, chosenWeapons, trained]);
    if (!ready) return;
    const t = setTimeout(look, 150);
    return () => clearTimeout(t);
  });

  const q = (kind: string, extra = "") => api("GET", `/api/campaigns/${campaign}/compendium?kind=${kind}&shared=true&limit=200${extra}`);
  Promise.all([q("class"), q("race"), q("equipment", "&category=armor"), q("equipment", "&category=weapon"), q("skill"),
               q("subrace"), q("background")])
    .then(([c, r, a, w, s, sr, b]) => { classes = c; raceSlugs = new Set(r.map((x: Opt) => x.slug)); races = [...r, ...sr].sort((x: Opt, y: Opt) => x.name.localeCompare(y.name));
                                         armors = a.filter((x: Opt) => x.slug !== "shield"); backgrounds = b;
                                         weapons = w; skillsList = s; return Promise.all([pickClass(), pickRace()]); })
    .then(() => { ready = true; }, (e) => { error = (e as Error).message; });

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
      await look();                              // proficiency with each weapon follows the class picked last
      const c = await api("POST", `/api/campaigns/${campaign}/characters`, sheetOf());
      onCreated(c.id);
    } catch (err) { error = (err as Error).message; }
  }
</script>

<form class="panel stack" onsubmit={create}>
  <h3>New character</h3>
  {#if !ready && !error}<p class="muted" role="status">Loading races and classes…</p>{/if}
  <div class="row">
    <label class="field">Name <input bind:value={name} data-testid="nc-name" /></label>
    <label class="field">Race <select bind:value={race} onchange={pickRace} data-testid="nc-race">{#each races as r}<option value={r.slug}>{r.name}</option>{/each}</select></label>
    <label class="field">Class <select bind:value={cls} onchange={pickClass} data-testid="nc-class">{#each classes as c}<option value={c.slug}>{c.name}</option>{/each}</select></label>
    <label class="field">Level <input type="number" min="1" max="20" bind:value={level} style="width:4rem" /></label>
    <label class="field">Background <select bind:value={background} data-testid="nc-background"><option value="">none or my own</option>
      {#each backgrounds as b}<option value={b.slug}>{b.name}</option>{/each}</select></label>
  </div>
  <div class="row">
    <label class="field">Ability scores <select bind:value={method} onchange={setMethod} data-testid="nc-method">
      <option value="array">the standard array</option><option value="points">point buy</option><option value="own">rolled or my own</option></select></label>
    {#if method === "points" && seen}
      <span class="small-text" class:over={seen.points.spent === null || seen.points.spent > seen.points.total} role="status" data-testid="nc-points">
        {seen.points.spent === null ? "Bought scores run from 8 to 15." : `${seen.points.spent} of ${seen.points.total} points spent`}</span>
    {/if}
    <span class="muted small-text">These are base scores; the race's increases are added for you.</span>
  </div>
  <div class="row">
    {#each ABIL as a}
      <label class="ab">{a.toUpperCase()}
        {#if method === "array"}
          <select value={abilities[a]} onchange={(e) => place(a, Number((e.target as HTMLSelectElement).value))} data-testid={`nc-${a}`}>
            {#each ARRAY as n}<option value={n}>{n}</option>{/each}</select>
        {:else}
          <input type="number" min={method === "points" ? 8 : 1} max={method === "points" ? 15 : 20} bind:value={abilities[a]} data-testid={`nc-${a}`} />
        {/if}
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
  </div>
  <fieldset class="picks weapons" data-testid="nc-weapons"><legend>Weapons</legend>
    {#each weapons as w}<label class:muted={!proficient(w.slug)}><input type="checkbox" value={w.slug} bind:group={chosenWeapons} data-testid={`nc-weapon-${w.slug}`} />
      {w.name}{#if !proficient(w.slug)}{" "}<span class="small-text">(not proficient)</span>{/if}</label>{/each}
  </fieldset>
  {#if trained || chosenWeapons.some((w) => !proficient(w))}
    <label class="small-text"><input type="checkbox" bind:checked={trained} data-testid="nc-trained" /> proficient with every weapon picked, from a trait or feat the list doesn't know about</label>
  {/if}
  <fieldset class="picks"><legend>Skill proficiencies{#if rule}: <span data-testid="nc-skill-count">{picked} of {rule.choose + extra} picked</span>{/if}</legend>
    {#each allSkills ? skillsList : listed as s}
      <label class:muted={granted.includes(s.slug)}>
        {#if granted.includes(s.slug)}<input type="checkbox" checked disabled data-testid={`nc-skill-${s.slug}`} /> {s.name}{" "}<span class="small-text">(from race or background)</span>
        {:else}<input type="checkbox" value={s.slug} bind:group={skills} data-testid={`nc-skill-${s.slug}`} /> {s.name}{/if}</label>
    {/each}
    {#if rule && !extra}<label class="small-text muted"><input type="checkbox" bind:checked={allSkills} data-testid="nc-skills-all" /> show every skill</label>{/if}
  </fieldset>
  {#if seen}
    <section class="preview" aria-label="What this comes to" data-testid="nc-preview">
      <span class="stat" data-testid="nc-ac"><span>AC</span> <b>{seen.ac}</b></span>
      <span class="stat" data-testid="nc-hp"><span>HP</span> <b>{seen.max_hp}</b></span>
      <span class="stat"><span>Initiative</span> <b>{signed(seen.initiative)}</b></span>
      <span class="stat"><span>Speed</span> <b>{seen.speed}</b></span>
      <ul class="attacks" data-testid="nc-attacks">
        {#each seen.attacks as a}<li>{a.name} <b>{signed(a.to_hit)}</b>, {a.damage} {a.damage_type}</li>{/each}
      </ul>
      {#if seen.notes.length}<ul class="notes" data-testid="nc-notes">{#each seen.notes as n}<li>{n}</li>{/each}</ul>{/if}
    </section>
  {/if}
  {#if previewError}<p class="muted small-text" data-testid="nc-preview-error">{previewError}</p>{/if}
  <button class="primary" disabled={!ready} data-testid="nc-create">Create</button>
  {#if error}<p class="error">{error}</p>{/if}
</form>

<style>
  .ab input { width: 3.5rem; }
  .bonus { color: var(--verdigris); font-size: 0.85em; margin-left: 2px; }
  .picks { display: grid; grid-template-columns: repeat(auto-fill, minmax(170px, 1fr)); gap: var(--s1) var(--s3);
           border: 1px solid var(--hairline); border-radius: var(--r-panel); }
  .weapons { max-height: 13rem; overflow: auto; }
  .over { color: var(--brass); }
  .preview { display: flex; flex-wrap: wrap; gap: var(--s2) var(--s4); align-items: baseline; padding: var(--s3);
             border: 1px solid var(--hairline); border-radius: var(--r-panel); }
  .preview b { font-size: 1.15em; }
  .attacks, .notes { flex-basis: 100%; margin: 0; padding: 0; list-style: none; }
  .attacks { display: flex; flex-wrap: wrap; gap: var(--s1) var(--s4); }
  .notes { color: var(--brass); }
</style>
