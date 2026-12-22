<script lang="ts">
  // The sheet's inventory (T7.1, T7.2, T7.5): a line can be linked to its compendium entry, which opens its card and,
  // for a magic item, counts its effects while it's worn or held (and attuned, where it asks) and shows its charges.
  import { untrack } from "svelte";
  import { api } from "../lib/api";
  import type { Roller } from "../lib/fmt";
  import EntryCard from "./EntryCard.svelte";

  let { campaign, s, d, save, tick, act, roll }:
    { campaign: number; s: any; d: any; save: (change: (sheet: any) => void) => Promise<boolean>;
      tick: (e: Event, change: (on: boolean) => (sheet: any) => void) => void;
      act: (path: string, body: object) => Promise<void>; roll: Roller } = $props();
  type Hit = { kind: string; slug: string; name: string };

  const rows = $derived<Record<number, any>>(Object.fromEntries((d.items ?? []).map((x: any) => [x.index, x])));
  // a short list opens by itself, once: adding a ninth item doesn't shut it
  const open = untrack(() => s.inventory.length <= 8);

  let name = $state("");
  let weight = $state(0);
  let hits = $state<Hit[]>([]);
  let linking = $state<number | null>(null);           // the line being linked, or null while adding a new one
  let linkName = $state("");
  let seq = 0;
  let timer: ReturnType<typeof setTimeout> | undefined;

  async function find(q: string) {
    const mine = ++seq;
    q = q.trim();
    if (q.length < 3) { hits = []; return; }
    try {
      const got = await Promise.all(["magic-item", "equipment"].map((kind) =>
        api("GET", `/api/campaigns/${campaign}/compendium?kind=${kind}&shared=true&limit=6&q=${encodeURIComponent(q)}`)
          .then((xs: any[]) => xs.map((x) => ({ kind, slug: x.slug, name: x.name })))));
      if (mine === seq) hits = got.flat();
    } catch { if (mine === seq) hits = []; }
  }
  const typed = (q: string) => { clearTimeout(timer); timer = setTimeout(() => find(q), 200); };
  function clear() { clearTimeout(timer); seq++; hits = []; }

  function add(hit?: Hit) {
    const n = (hit?.name ?? name).trim(), w = Math.max(0, Number(weight) || 0);
    if (!n) return;
    name = ""; weight = 0; clear();
    save((sh) => sh.inventory.push({ name: n, qty: 1, weight: w, notes: "", ...(hit ? { slug: hit.slug } : {}) }));
  }
  function startLink(i: number) {
    linking = i;
    linkName = s.inventory[i].name;
    find(linkName);
  }
  function link(i: number, slug: string | null) {
    const was = s.inventory[i].name;
    linking = null; clear();
    save((sh) => { const it = sh.inventory[i]; if (it?.name === was) { it.slug = slug; if (!slug) { it.worn = false; it.charges_used = 0; } } });
  }

  let dlg: HTMLDialogElement | undefined = $state();
  let card = $state<any>(null);
  let cardError = $state("");
  async function openCard(row: any) {
    cardError = "";
    try {
      card = await api("GET", `/api/campaigns/${campaign}/compendium/${row.kind}/${row.slug}`);
      queueMicrotask(() => dlg?.showModal());
    } catch (err) { cardError = (err as Error).message; }
  }
  const charge = (i: number, use: number) => act("/charges", { index: i, slug: s.inventory[i].slug, use });
  const back = (r: string | null) => r === null ? "they don't come back" : r === "all" ? "all back at dawn" : `${r} back at dawn`;
</script>

{#snippet found(pick: (h: Hit) => void)}
  {#if hits.length}
    <div class="hits" data-testid="inv-hits">
      {#each hits as h (h.kind + h.slug)}
        <button type="button" class="small ghost" onclick={() => pick(h)} data-testid={`inv-hit-${h.slug}`}>{h.name}
          <span class="muted">{h.kind === "magic-item" ? "magic item" : "equipment"}</span></button>
      {/each}
    </div>
  {/if}
{/snippet}

<details class="fold" {open} data-testid="sheet-inventory">
  <summary><b>Inventory</b> <span class="muted" data-testid="carried">{d.carried.weight} of {d.carried.capacity} lb carried</span>
    <span class="muted" data-testid="attuned-count">· attuned {d.attuned} of 3</span></summary>
  {#if cardError}<p class="error" role="alert">{cardError}</p>{/if}
  {#each s.inventory as it, i}
    {@const row = rows[i]}
    <div class="item" data-testid={`inv-${i}`}>
      <div class="line">
        <span>{it.qty} ×
          {#if row?.known}<button class="link" onclick={() => openCard(row)} data-testid={`inv-card-${i}`}>{it.name}</button>{:else}{it.name}{/if}</span>
        {#if it.weight}<span class="muted small-text">{it.weight * it.qty} lb</span>{/if}
        {#if row?.effects?.length}
          <label class="small-text"><input type="checkbox" checked={!!it.worn} data-testid={`inv-worn-${i}`}
            onchange={(e) => tick(e, (on) => (sh) => (sh.inventory[i].worn = on))} /> worn or in hand</label>
        {/if}
        {#if !row?.known || row.needs_attunement || it.attuned}
          <label class="small-text"><input type="checkbox" checked={!!it.attuned} data-testid={`inv-attune-${i}`}
            onchange={(e) => tick(e, (on) => (sh) => { sh.inventory[i].attuned = on; if (on && row?.effects?.length) sh.inventory[i].worn = true; })} /> attuned</label>
        {/if}
        <span class="grow"></span>
        {#if it.slug}<button class="small ghost" onclick={() => link(i, null)} data-testid={`inv-unlink-${i}`}>unlink</button>
        {:else}<button class="small ghost" onclick={() => startLink(i)} aria-label={`Link ${it.name} to its entry`} data-testid={`inv-link-${i}`}>link</button>{/if}
        <button class="small ghost" onclick={() => save((sh) => sh.inventory.splice(i, 1))} aria-label={`Remove ${it.name}`}>remove</button>
      </div>
      {#if row?.effects?.length || (row && !row.known)}
        <p class="small-text state" class:on={row.active} data-testid={`inv-state-${i}`}>{row.effects.join(", ")}{row.effects.length && row.why ? ": " : ""}{row.why}</p>
      {/if}
      {#if row?.charges}
        {@const ch = row.charges}
        <div class="line small-text" data-testid={`inv-charges-${i}`}>
          <span><b class="count">{ch.left}</b> of {ch.max} charges</span>
          <button class="small" disabled={!ch.left} onclick={() => charge(i, 1)} aria-label={`Use a charge of ${it.name}`} data-testid={`inv-use-${i}`}>Use 1</button>
          <button class="small ghost" disabled={!ch.used} onclick={() => charge(i, -1)} aria-label={`Give ${it.name} a charge back`} data-testid={`inv-back-${i}`}>Give back</button>
          <span class="muted">{back(ch.recharge)}</span>
        </div>
      {/if}
      {#if linking === i}
        <form class="line" onsubmit={(e) => { e.preventDefault(); find(linkName); }}>
          <input bind:value={linkName} oninput={() => typed(linkName)} aria-label="Find its entry" data-testid="inv-link-search" />
          <button type="button" class="small ghost" onclick={() => { linking = null; clear(); }}>Cancel</button>
        </form>
        {@render found((h) => link(i, h.slug))}
        {#if !hits.length}<p class="muted small-text">No entry matches yet.</p>{/if}
      {/if}
    </div>
  {/each}
  <form class="row" onsubmit={(e) => { e.preventDefault(); add(); }}>
    <input placeholder="Add an item" aria-label="Add an item" bind:value={name} data-testid="inv-new"
           oninput={() => { linking = null; typed(name); }} />
    <label class="small-text">lb <input type="number" min="0" step="0.5" bind:value={weight} class="amt" /></label>
    <button class="small" data-testid="inv-add">Add</button>
  </form>
  {#if linking === null}{@render found(add)}{/if}
  <div class="row">
    {#each ["cp", "sp", "ep", "gp", "pp"] as coin}
      <label>{coin} <input type="number" min="0" value={s.currency[coin] ?? 0} style="width:5rem"
        onchange={(e) => save((sh) => (sh.currency[coin] = Number((e.target as HTMLInputElement).value)))} /></label>
    {/each}
  </div>
</details>

<dialog bind:this={dlg} aria-label={card?.data?.name ?? "Item"} data-testid="item-card-dialog"
        onclose={() => (card = null)} onclick={(e) => { if (e.target === dlg) dlg?.close(); }}>
  {#if card}
    <EntryCard entry={card} {roll} {campaign} />
    <div class="row end"><button class="small" onclick={() => dlg?.close()} data-testid="item-card-close">Close</button></div>
  {/if}
</dialog>

<style>
  .fold { border-top: 1px solid var(--hairline); padding-top: var(--s2); }
  .fold summary { cursor: pointer; }
  .item { border-bottom: 1px solid var(--hairline); padding: 2px 0; }
  .line { display: flex; gap: 0.4rem; align-items: center; flex-wrap: wrap; }
  .link { padding: 0.1rem 0.2rem; text-align: left; background: none; border-color: transparent; color: inherit; text-decoration: underline dotted; }
  .state { margin: 0 0 0.2rem 1.2rem; color: var(--muted); }
  .state.on { color: var(--verdigris); }
  .count { font-variant-numeric: tabular-nums; }
  .hits { display: flex; flex-wrap: wrap; gap: var(--s1); margin: var(--s1) 0; }
  .amt { width: 4rem; }
  form.row, .fold > .row { margin-top: var(--s1); flex-wrap: wrap; }
  .end { justify-content: flex-end; margin-top: var(--s2); }
  dialog { background: transparent; color: var(--text); border: none; padding: 0; max-width: min(32rem, 94vw); max-height: 90vh; }
  dialog::backdrop { background: var(--scrim); }
</style>
