<script lang="ts">
  import { api, token, setToken } from "./lib/api";
  import Login from "./pages/Login.svelte";
  import Invite from "./pages/Invite.svelte";
  import Campaigns from "./pages/Campaigns.svelte";
  import CampaignPage from "./pages/CampaignPage.svelte";
  import PrintPage from "./pages/PrintPage.svelte";

  let route = $state(location.hash.slice(1) || "/");
  let me = $state<{ id: number; username: string; is_admin: boolean } | null>(null);
  let ready = $state(false);

  window.addEventListener("hashchange", () => (route = location.hash.slice(1) || "/"));

  async function loadMe() {
    me = null;
    if (token()) {
      try { me = await api("GET", "/api/me"); } catch { me = null; }
    }
    ready = true;
  }
  loadMe();

  async function logout() {
    try { await api("POST", "/api/auth/logout"); } catch { /* the token may already be dead */ }
    setToken(null);
    me = null;
    location.hash = "/";
  }

  const inviteCode = $derived(route.startsWith("/invite/") ? route.slice(8) : null);
  const campaignMatch = $derived(route.match(/^\/campaign\/(\d+)(\/print)?(?:\?(.*))?$/));
  const campaignId = $derived(campaignMatch ? Number(campaignMatch[1]) : null);
  const printQuery = $derived(campaignMatch?.[2] ? campaignMatch[3] ?? "" : null);    // T5.10
</script>

<header class="row app-head">
  <strong class="brand serif">DM Suite</strong>
  {#if me}
    <span class="spacer"></span>
    <a href="#/">Campaigns</a>
    <span class="muted">{me.username}</span>
    <button class="quiet small" onclick={logout} data-testid="logout">Log out</button>
  {/if}
</header>

<main>
  {#if !ready}
    <p class="muted">Loading…</p>
  {:else if inviteCode}
    <Invite code={inviteCode} {me} onDone={loadMe} />
  {:else if !me}
    <Login onDone={loadMe} />
  {:else if campaignId && printQuery !== null}
    <PrintPage campaign={campaignId} query={printQuery} />
  {:else if campaignId}
    <CampaignPage id={campaignId} />
  {:else}
    <Campaigns {me} />
  {/if}
</main>

<style>
  .app-head { padding: var(--s1) var(--s4); border-bottom: 1px solid var(--hairline); background: var(--surface); gap: var(--s3); }
  .brand { font-size: var(--fs-md); letter-spacing: 0.02em; color: var(--brass); }
  .spacer { flex: 1; }
  main { padding: var(--s4); max-width: 1180px; margin: 0 auto; }
</style>
