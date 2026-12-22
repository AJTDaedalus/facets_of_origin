<script lang="ts">
  import { api } from "../lib/api";
  import Backups from "../components/Backups.svelte";

  let { me }: { me: { is_admin: boolean } } = $props();
  // campaign cards (T6.15): the title, your role and who plays; the folder, small, for GMs
  type C = { id: number; title: string; role: string; players?: string[]; folder?: string };
  type F = { folder: string; slug: string; title: string };
  let campaigns = $state<C[]>([]);
  let available = $state<F[]>([]);
  let error = $state("");
  let loading = $state(true);

  async function load() {
    try {
      campaigns = await api("GET", "/api/campaigns");
      if (me.is_admin) available = await api("GET", "/api/campaigns/available");
    } catch (err) { error = (err as Error).message; }
    finally { loading = false; }
  }
  load();

  async function add(folder: string) {
    error = "";
    try {
      const c = await api("POST", "/api/campaigns", { folder });
      location.hash = `/campaign/${c.id}`;
    } catch (err) { error = (err as Error).message; }
  }
  const ROLE: Record<string, string> = { dm: "You run it", codm: "Co-DM", player: "You play", spectator: "You watch" };
  const players = (c: C) => !c.players?.length ? "No players yet" : c.players.length === 1 ? `Player: ${c.players[0]}`
    : `Players: ${c.players.slice(0, 4).join(", ")}${c.players.length > 4 ? ` and ${c.players.length - 4} more` : ""}`;
  const folderName = (path: string) => path.split(/[\\/]/).filter(Boolean).pop() ?? path;
</script>

<section class="stack">
  <h2 class="serif">Your campaigns</h2>
  {#if loading}<p class="muted" data-testid="loading">Loading…</p>
  {:else if campaigns.length === 0}
    <p class="muted">{me.is_admin ? "None yet. Open one of the campaign folders below to start." : "None yet. Ask your DM for an invite link."}</p>
  {/if}
  <div class="cards">
    {#each campaigns as c (c.id)}
      <a class="card panel" href={`#/campaign/${c.id}`} data-testid="campaign-link">
        <span class="title serif">{c.title}</span>
        <span class="row meta"><span class="chip" class:gm={c.role === "dm" || c.role === "codm"}>{ROLE[c.role] ?? c.role}</span>
          <span class="muted small-text" data-testid="campaign-players">{players(c)}</span></span>
        {#if c.folder}<span class="folder" title={c.folder}>{c.folder}</span>{/if}
      </a>
    {/each}
  </div>

  {#if me.is_admin && available.length}
    <h3>Campaign folders on this server</h3>
    <div class="cards">
      {#each available as f (f.folder)}
        <div class="card panel new">
          <span class="title serif">{f.title}</span>
          <span class="folder" title={f.folder}>{folderName(f.folder)}</span>
          <button onclick={() => add(f.folder)} data-testid={`add-${f.slug}`}>Open as DM</button>
        </div>
      {/each}
    </div>
  {/if}
  {#if me.is_admin}<Backups />{/if}
  {#if error}<p class="error">{error}</p>{/if}
</section>

<style>
  h2 { margin: var(--s2) 0 0; font-size: var(--fs-xl); }
  h3 { margin: var(--s4) 0 0; }
  .cards { display: grid; grid-template-columns: repeat(auto-fill, minmax(17rem, 1fr)); gap: var(--s3); }
  .card { display: flex; flex-direction: column; gap: var(--s2); color: inherit; text-decoration: none; min-width: 0;
          border-top: 3px solid var(--brass); transition: background 0.1s; }
  a.card:hover { background: var(--raised); }
  a.card:hover .title { text-decoration: underline; text-decoration-color: var(--brass); }
  .card.new { border-top-color: var(--control); border-style: dashed; border-top-style: solid; }
  .card.new button { align-self: flex-start; margin-top: auto; }
  .title { font-size: var(--fs-lg); font-weight: 600; color: var(--text); overflow-wrap: anywhere; }
  .meta { gap: var(--s2); }
  .folder { font-size: var(--fs-cap); color: var(--muted); overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
            font-family: ui-monospace, monospace; }
</style>
