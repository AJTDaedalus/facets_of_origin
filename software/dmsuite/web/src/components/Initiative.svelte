<script lang="ts">
  // The initiative tracker beside the map (TASKS T2.10).
  import { api } from "../lib/api";
  import { ask } from "../lib/confirm.svelte";

  let { campaign, state: tr, isGm, mine, tokens, changed }:
    { campaign: number; state: any; isGm: boolean; mine: (tokenId: number | null) => boolean;
      tokens: any[]; changed: () => void } = $props();
  let error = $state("");
  let extra = $state("");
  const post = async (path: string, body: object = {}) => {
    error = "";
    try { await api("POST", `/api/campaigns/${campaign}/initiative/${path}`, body); changed(); }
    catch (e) { error = (e as Error).message; }
  };
  // a number typed in (P6-D6): the GM's for anyone, a player's for their own blank entry, once
  let typing = $state<string | null>(null);
  let typed = $state<number | string | null>(null);   // a number input binds a number, or null when empty (F1)
  const canType = (e: any) => isGm || (mine(e.token) && e.init === null);
  function startTyping(e: any) { typing = e.id; typed = e.init; }
  // Enter, Escape and blur each end the edit, and removing the field fires blur too, so only the first one
  // counts (review F2); Escape and an empty field cancel
  async function finish(e: any, commit: boolean) {
    if (typing !== e.id) return;
    typing = null;
    const n = Number(typed);
    if (!commit || typed === null || typed === "" || !Number.isInteger(n) || n === e.init) return;
    await post("set", { entry: e.id, init: n });
  }
  const focus = (el: HTMLInputElement) => { el.focus(); el.select(); };
  const current = $derived(tr?.entries?.find((e: any) => e.id === tr.current) ?? null);
  const myTurn = $derived(!!current && mine(current.token));
  const notIn = $derived(tokens.filter((t) => !(tr?.entries ?? []).some((e: any) => e.token === t.id)));

  // condition timers (T3.14), dying PCs and their death saves (T3.15)
  const CONDITIONS = ["blinded", "charmed", "deafened", "frightened", "grappled", "incapacitated", "invisible",
                      "paralyzed", "petrified", "poisoned", "prone", "restrained", "stunned", "unconscious"];
  const effects = $derived<any[]>(tr?.effects ?? []);
  const inOrder = $derived(new Set((tr?.entries ?? []).map((e: any) => e.token)));
  const loose = $derived(effects.filter((f) => !inOrder.has(f.token)));
  const tokenOf = (id: number | null) => tokens.find((t) => t.id === id);
  const isPc = (e: any) => tokenOf(e.token)?.kind === "pc";
  function dying(id: number | null): string {
    const t = tokenOf(id);
    if (!t?.death || t.hp !== 0) return "";
    if (t.death.dead) return "dead";
    if (t.death.stable) return "stable";
    return `dying ✓${t.death.success} ✗${t.death.failure}`;
  }
  async function deathSave(id: number) {
    error = "";
    try { await api("POST", `/api/campaigns/${campaign}/tokens/${id}/death-save`); changed(); }
    catch (e) { error = (e as Error).message; }
  }
  async function dropTimer(fid: string) {
    error = "";
    try { await api("DELETE", `/api/campaigns/${campaign}/initiative/effects/${fid}`); changed(); }
    catch (e) { error = (e as Error).message; }
  }
  let tTok = $state(""), tCond = $state("poisoned"), tKind = $state("rounds"), tAnchor = $state(""),
      tTurns = $state(1), tAbility = $state("con"), tDc = $state(12);
  // lair actions (T6.45): on the lair's turn the GM sees its creature's lair actions and uses one; one a round,
  // and not the same one two rounds running
  let lairActs = $state<{ name: string; desc: string }[]>([]);
  const lairTok = $derived<number | null>(isGm && tr?.active && current?.lair != null ? current.lair : null);
  $effect(() => {
    const tid = lairTok;
    lairActs = [];
    if (tid == null) return;
    let live = true;
    api("GET", `/api/campaigns/${campaign}/tokens/${tid}/monster`)
      .then((r: any) => { if (live) lairActs = r.features?.lair ?? []; })
      .catch(() => {});                       // an NPC's hand-made lair has no stat block to read
    return () => { live = false; };
  });
  const lastLair = $derived<{ n: number; round: number } | undefined>(lairTok != null ? tokenOf(lairTok)?.monster_state?.lair : undefined);
  async function useLair(tid: number, n: number, op: "use" | "undo" = "use") {
    error = "";
    try { await api("POST", `/api/campaigns/${campaign}/tokens/${tid}/monster`, { op, action: `lair:${n}` }); changed(); }
    catch (e) { error = (e as Error).message; }
  }
  const lairless = $derived(tokens.filter((t) => t.kind !== "pc" && !(tr?.entries ?? []).some((e: any) => e.lair === t.id)));
  let lairPick = $state("");
  // surprise from Stealth (T6.47): the side that's sneaking, picked as combat starts
  let sneak = $state<"" | "monsters" | "party">("");
  let groupCheck = $state(false);
  async function start() {
    await post("start", sneak ? { sneak, check: groupCheck ? "group" : "individual" } : {});
    if (!error) sneak = "";
  }
  function addTimer() {
    const body: any = { token: Number(tTok), condition: tCond };
    if (tKind === "rounds") Object.assign(body, { kind: "end", turns: Number(tTurns) || 1 });
    else if (tKind === "save") Object.assign(body, { kind: "save", ability: tAbility, dc: Number(tDc) || 10 });
    else Object.assign(body, { kind: tKind, turns: 1, anchor: tAnchor || undefined });
    post("effects", body);
  }
</script>

{#snippet timer(f: any)}
  <div class="row eff small-text" data-testid="init-effect"><span class="grow">{f.condition}: <span class="muted">{f.text}</span></span>
    {#if isGm}<button class="ghost small" onclick={() => dropTimer(f.id)} title="Drop the timer (the condition stays)" data-testid="init-effect-drop">✕</button>{/if}</div>
{/snippet}

<div class="panel stack init" data-testid="initiative">
  <div class="row"><h4 class="serif">Initiative</h4>
    {#if tr?.active}<span class="muted" data-testid="init-round">round {tr.round}</span>{/if}</div>
  {#each tr?.entries ?? [] as e (e.id)}
    {@const tk = isGm ? tokenOf(e.token) : undefined}
    <div class="row entry" class:now={e.id === tr.current} aria-current={tr?.active && e.id === tr.current ? "true" : undefined}
         data-testid="init-entry">
      <!-- a word between one row's name and the next row's number, so "Goblin" then "20" never reads as
           "Goblin 20" (a player's page has to be checkable for a hidden "Goblin 2") -->
      <span class="visually-hidden">initiative</span>
      {#if typing === e.id}
        <input class="num-in" type="number" min="-20" max="60" bind:value={typed} aria-label={`Initiative for ${e.name}`}
               onkeydown={(k) => { if (k.key === "Enter") finish(e, true); if (k.key === "Escape") finish(e, false); }}
               onblur={() => finish(e, true)} use:focus data-testid="init-set-input" />
      {:else if canType(e)}
        <button class="num ghost" onclick={() => startTyping(e)} title="Type a number" data-testid="init-num">{e.init ?? "–"}</button>
      {:else}<b class="num">{e.init ?? (e.rolled ? "·" : "–")}</b>{/if}
      <span class="grow who">{e.name}</span>
      {#if tk && tk.hp !== undefined && tk.hp !== null}
        <span class="stat" class:low={tk.hp_max && tk.hp * 2 <= tk.hp_max} title="Hit points" data-testid="init-hp">{tk.hp}<span class="muted">/{tk.hp_max ?? "?"}</span></span>{/if}
      {#if tk && tk.ac !== undefined && tk.ac !== null}<span class="stat muted" title="Armour class" data-testid="init-ac">AC {tk.ac}</span>{/if}
      {#if e.surprised}<span class="tag" title={e.surprised === "rage" ? "Surprised; acts on the first turn only by raging first"
                                                : "Loses the first turn"} data-testid="init-surprised">surprised</span>{/if}
      {#if tk?.fallen}<span class="tag" data-testid="init-fallen" title="Leaves the initiative when this turn ends">{tk.fallen}</span>{/if}
      {#if dying(e.token)}<span class="tag" data-testid="init-dying">{dying(e.token)}</span>{/if}
      {#if dying(e.token).startsWith("dying") && tr.active && e.id === tr.current && (isGm || (mine(e.token) && !e.death_rolled))}
        <button class="small" onclick={() => deathSave(e.token)} data-testid="init-death">Death save</button>{/if}
      {#if tr.active && e.lair == null && (isGm || mine(e.token))}
        <button class="small toggle react" aria-pressed={!!e.reacted} onclick={() => post("reaction", { entry: e.id, used: !e.reacted })}
                aria-label={`${e.name}'s reaction: ${e.reacted ? "used" : "ready"}`}
                title={e.reacted ? "Reaction used; it's back when this turn starts" : "Mark the reaction used"} data-testid="init-react">R</button>
      {:else if e.reacted}<span class="tag" title="Reaction used" data-testid="init-reacted">reaction used</span>{/if}
      {#if e.init === null && (isGm || mine(e.token))}
        <button class="small" onclick={() => post("roll", { who: e.id })} data-testid="init-roll">Roll</button>{/if}
      {#if isGm}<button class="ghost small" onclick={() => post("remove", { entry: e.id })} title="Remove">✕</button>{/if}
    </div>
    {#if tk && ((tk.conditions ?? []).length || tk.concentration)}
      <div class="row conds" data-testid="init-conds">{#each tk.conditions ?? [] as c}<span class="chip">{c}</span>{/each}
        {#if tk.concentration}<span class="chip gm" title="Concentrating">◆ {tk.concentration}</span>{/if}</div>{/if}
    {#if isGm && e.lair != null && tr.active && e.id === tr.current}
      <div class="stack lair small-text" data-testid="lair-turn">
        {#each lairActs as l, i (i)}
          {@const usedNow = lastLair?.round === tr.round}
          {@const wasLast = lairActs.length > 1 && lastLair?.n === i + 1 && lastLair?.round === tr.round - 1}
          <div class="row lair-act" data-testid="lair-action">
            <span class="grow"><b>{l.name || `Lair action ${i + 1}`}.</b> {l.desc}</span>
            <button class="small" disabled={usedNow || wasLast} onclick={() => useLair(e.lair, i + 1)} data-testid="lair-use"
                    title={wasLast ? "Used last round" : usedNow ? "A lair action has been used this round" : "Use it now"}>
              {usedNow && lastLair?.n === i + 1 ? "used" : wasLast ? "last round" : "use"}</button>
            {#if usedNow && lastLair?.n === i + 1}
              <button class="small ghost" onclick={() => useLair(e.lair, i + 1, "undo")} data-testid="lair-undo"
                      title="Take back this round's lair action">undo</button>
            {/if}
          </div>
        {:else}<p class="muted">No lair actions in this creature's data: run them from your notes.</p>{/each}
        <p class="muted">One lair action a round, and not the same one two rounds running.</p>
      </div>
    {/if}
    {#each effects.filter((f) => f.token === e.token) as f (f.id)}{@render timer(f)}{/each}
  {/each}
  {#each loose as f (f.id)}<div class="small-text muted">{tokenOf(f.token)?.name ?? "a token"}</div>{@render timer(f)}{/each}
  {#if !(tr?.entries ?? []).length}<p class="muted small-text">No one is in initiative.</p>{/if}
  {#if tr?.active && (isGm || myTurn)}
    <div class="row">
      {#if isGm}<button class="ghost small" onclick={() => post("prev")}>Back</button>{/if}
      <button class="small primary" onclick={() => post("next", { from: tr.current })} data-testid="init-next">{isGm ? "Next turn" : "End my turn"}</button>
      {#if current && (isGm || myTurn)}<button class="ghost small" onclick={() => post("delay", { entry: current.id })}>Delay</button>{/if}
    </div>
  {/if}
  {#if isGm}
    <div class="row">
      {#if notIn.length}<button class="small ghost" onclick={() => post("add", { tokens: notIn.map((t) => t.id) })} data-testid="init-add-all">Add all tokens</button>{/if}
      <button class="small ghost" onclick={() => post("roll", { who: "monsters" })} data-testid="init-roll-monsters">Roll for monsters</button>
    </div>
    {#if (tr?.entries ?? []).length}
      <details data-testid="timer-form"><summary class="small-text">Timed condition</summary>
        <div class="stack small-text">
          <select bind:value={tTok} aria-label="Token" data-testid="timer-token"><option value="">token…</option>
            {#each tokens as t (t.id)}<option value={String(t.id)}>{t.name}</option>{/each}</select>
          <select bind:value={tCond} aria-label="Condition" data-testid="timer-condition">{#each CONDITIONS as c}<option value={c}>{c}</option>{/each}</select>
          <select bind:value={tKind} aria-label="How long" data-testid="timer-kind">
            <option value="rounds">for rounds (the current turn's)</option>
            <option value="start">until the start of a turn</option>
            <option value="end">until the end of a turn</option>
            <option value="save">until a save, end of its turns</option></select>
          {#if tKind === "rounds"}<label>rounds <input type="number" min="1" max="100" bind:value={tTurns} data-testid="timer-turns" /></label>
          {:else if tKind === "save"}
            <div class="row"><select bind:value={tAbility} aria-label="Saving throw ability" data-testid="timer-ability">
              {#each ["str", "dex", "con", "int", "wis", "cha"] as a}<option value={a}>{a.toUpperCase()}</option>{/each}</select>
              <label>DC <input type="number" min="1" max="40" bind:value={tDc} data-testid="timer-dc" /></label></div>
          {:else}
            <select bind:value={tAnchor} aria-label="Whose turn" data-testid="timer-anchor"><option value="">whose turn: the current one</option>
              {#each tr.entries as e (e.id)}<option value={e.id}>{e.name}</option>{/each}</select>
          {/if}
          <button class="small" disabled={!tTok} onclick={addTimer} data-testid="timer-add">Add</button>
        </div>
      </details>
    {/if}
    <div class="row"><input class="grow" placeholder="Other entry" aria-label="Add another entry by name" bind:value={extra} />
      <button class="small ghost" disabled={!extra.trim()} onclick={() => { post("add", { names: [extra] }); extra = ""; }} aria-label="Add the entry">+</button></div>
    {#if lairless.length}
      <div class="row"><select class="grow" bind:value={lairPick} aria-label="A lair for" data-testid="init-lair-pick">
          <option value="">lair for…</option>{#each lairless as t (t.id)}<option value={String(t.id)}>{t.name}</option>{/each}</select>
        <button class="small ghost" disabled={!lairPick} title="An entry at initiative 20 that loses ties"
                onclick={() => { post("add", { lair: [Number(lairPick)] }); lairPick = ""; }} data-testid="init-lair-add">Add lair</button></div>
    {/if}
    {#if !tr?.active && (tr?.entries ?? []).length}
      <!-- surprise is settled before the first turn (T6.31): a surprised side loses it -->
      <div class="row small-text" role="group" aria-label="Surprise" data-testid="init-surprise">
        <span class="muted">surprised:</span>
        {#each [["monsters", "Monsters"], ["party", "Party"]] as [side, l]}
          {@const on = (tr.entries ?? []).some((e: any) => e.surprised && (side === "party") === isPc(e))}
          <button class="small toggle" aria-pressed={on} onclick={() => post("surprise", { side, on: !on })}
                  data-testid={`init-surprise-${side}`}>{l}</button>
        {/each}
      </div>
    {/if}
    {#if !tr?.active && (tr?.entries ?? []).length}
      <!-- or roll it (T6.47): the sneaking side's Stealth against the other side's passive Perception, at the start -->
      <div class="row small-text" data-testid="init-sneak">
        <label class="row">sneaking <select bind:value={sneak} data-testid="init-sneak-side"
                title="Rolls Stealth against passive Perception when combat starts, in place of the toggles">
          <option value="">no one</option><option value="monsters">monsters</option><option value="party">party</option></select></label>
        {#if sneak}<label class="row" title="The group hides from a creature when at least half of it does. Each creature is judged against its own passive Perception, so the group can hide from one and not another. Ties go to the sneakers.">
          <input type="checkbox" bind:checked={groupCheck} data-testid="init-sneak-group" /> group check</label>{/if}
      </div>
    {/if}
    <div class="row">
      {#if !tr?.active}<button class="small primary" disabled={!(tr?.entries ?? []).length} onclick={start} data-testid="init-start">{sneak ? "Roll surprise, start" : "Start combat"}</button>
      {:else}<button class="small danger" onclick={async () => { if (await ask({ title: "End combat?", body: "The tracker is cleared for everyone.", ok: "End combat", danger: true })) post("end"); }} data-testid="init-end">End combat</button>{/if}
    </div>
  {/if}
  {#if error}<p class="error">{error}</p>{/if}
</div>

<style>
  button.num { min-width: 2.2rem; padding: 0 0.3rem; font-weight: 700; }
  .num-in { width: 3.6rem; }
  .react[aria-pressed="true"] { text-decoration: line-through; opacity: 0.75; }

  .init { font-size: var(--fs-sm); gap: var(--s2); padding: var(--s3); }
  h4 { margin: 0; font-size: var(--fs-md); }
  .entry { gap: 0.4rem; padding: 0.2rem 0.4rem; border-radius: var(--r-control); border: 1px solid transparent;
           font-size: var(--fs-base); font-variant-numeric: tabular-nums; }
  .entry.now { background: color-mix(in srgb, var(--brass) 18%, var(--raised)); border-color: var(--brass); }
  .entry.now .who::before { content: "▶ "; color: var(--brass); font-size: 0.8em; }
  .num { width: 1.8rem; text-align: right; }
  .who { min-width: 0; overflow-wrap: anywhere; }
  .stat { font-size: var(--fs-sm); white-space: nowrap; }
  .stat.low { color: var(--blood); }
  .stat.low::after { content: " ▼"; font-size: 0.7em; }
  .conds { padding-left: 2.6rem; gap: var(--s1); margin-top: -0.2rem; }
  .eff { padding-left: 2.2rem; }
  .lair { padding: var(--s1) var(--s2) var(--s1) 2.2rem; gap: var(--s1); }
  .lair p { margin: 0; }
  .lair-act { align-items: baseline; gap: var(--s2); }
</style>
