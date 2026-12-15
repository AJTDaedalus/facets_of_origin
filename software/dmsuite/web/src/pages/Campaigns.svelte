<script lang="ts">
  import { api } from "../lib/api";

  let { me }: { me: { is_admin: boolean } } = $props();
  type C = { id: number; title: string; role: string };
  type F = { folder: string; slug: string; title: string };
  let campaigns = $state<C[]>([]);
  let available = $state<F[]>([]);
  let error = $state("");

  async function load() {
    campaigns = await api("GET", "/api/campaigns");
    if (me.is_admin) available = await api("GET", "/api/campaigns/available");
  }
  load();

  async function add(folder: string) {
    error = "";
    try {
      const c = await api("POST", "/api/campaigns", { folder });
      location.hash = `/campaign/${c.id}`;
    } catch (err) { error = (err as Error).message; }
  }
</script>

<section class="stack">
  <h2>Your campaigns</h2>
  {#if campaigns.length === 0}<p class="muted">None yet.</p>{/if}
  {#each campaigns as c (c.id)}
    <a class="panel row campaign" href={`#/campaign/${c.id}`} data-testid="campaign-link">
      <strong>{c.title}</strong><span class="muted">{c.role}</span>
    </a>
  {/each}

  {#if me.is_admin && available.length}
    <h3>Campaign folders on this server</h3>
    {#each available as f (f.folder)}
      <div class="panel row">
        <span>{f.title}</span><span class="muted">{f.folder}</span>
        <button onclick={() => add(f.folder)} data-testid={`add-${f.slug}`}>Open as DM</button>
      </div>
    {/each}
  {/if}
  {#if error}<p class="error">{error}</p>{/if}
</section>

<style>.campaign { color: inherit; text-decoration: none; justify-content: space-between; }</style>
