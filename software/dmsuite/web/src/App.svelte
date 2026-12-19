<script lang="ts">
  import { api, token, setToken } from "./lib/api";
  import Login from "./pages/Login.svelte";
  import Invite from "./pages/Invite.svelte";
  import Campaigns from "./pages/Campaigns.svelte";
  import CampaignPage from "./pages/CampaignPage.svelte";
  import PrintPage from "./pages/PrintPage.svelte";
  import Reset from "./pages/Reset.svelte";
  import Account from "./pages/Account.svelte";
  import ConfirmHost from "./components/ConfirmHost.svelte";
  import { crumb } from "./lib/crumb.svelte";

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

  // the account menu (T6.15): who you are, and Log out
  let menuOpen = $state(false);
  let menuEl: HTMLElement | undefined = $state();
  function outside(e: Event) { if (menuOpen && menuEl && !menuEl.contains(e.target as Node)) menuOpen = false; }

  async function logout() {
    menuOpen = false;
    try { await api("POST", "/api/auth/logout"); } catch { /* the token may already be dead */ }
    setToken(null);
    me = null;
    location.hash = "/";
  }

  const inviteCode = $derived(route.startsWith("/invite/") ? route.slice(8) : null);
  const resetCode = $derived(route.startsWith("/reset/") ? route.slice(7) : null);       // T6.40
  const campaignMatch = $derived(route.match(/^\/campaign\/(\d+)(\/print)?(?:\?(.*))?$/));
  const campaignId = $derived(campaignMatch ? Number(campaignMatch[1]) : null);
  const printQuery = $derived(campaignMatch?.[2] ? campaignMatch[3] ?? "" : null);    // T5.10
</script>

<svelte:window onpointerdown={outside} onkeydown={(k) => { if (k.key === "Escape" && menuOpen) menuOpen = false; }} />

<header class="app-head">
  <a class="brand" href="#/" aria-label="DM Suite, your campaigns" data-testid="brand">
    <!-- a lantern, drawn here so the app carries no image files (T6.15) -->
    <svg class="mark" viewBox="0 0 24 24" aria-hidden="true" width="22" height="22">
      <path class="metal" d="M9.5 3.2a2.5 2.5 0 0 1 5 0" />
      <path class="metal" d="M7.5 6h9l-1 1.8h-7z" />
      <rect class="glass" x="7.6" y="7.8" width="8.8" height="10.4" rx="1.6" />
      <path class="flame" d="M12 9.6c1.5 1.7 2.3 3 2.3 4.3a2.3 2.3 0 0 1-4.6 0c0-1 .5-1.8 1.2-2.6.1.8.5 1.3 1 1.5-.3-1.1-.1-2.2.1-3.2z" />
      <path class="metal" d="M7 18.2h10l-.8 2.2H7.8z" />
    </svg>
    <span class="word serif">DM Suite</span>
  </a>
  {#if me}
    <nav class="crumbs" aria-label="Breadcrumb" data-testid="breadcrumb">
      <a href="#/" aria-current={campaignId ? undefined : "page"}>Campaigns</a>
      {#if campaignId && crumb.id === campaignId && crumb.campaign}
        <span class="sep" aria-hidden="true">/</span><span class="here serif" aria-current="page" data-testid="crumb-campaign">{crumb.campaign}</span>
      {/if}
    </nav>
    <div class="account" bind:this={menuEl}>
      <button class="quiet who" aria-haspopup="true" aria-expanded={menuOpen} aria-controls="account-menu"
              onclick={() => (menuOpen = !menuOpen)} data-testid="account">
        <span class="initial" aria-hidden="true">{me.username.slice(0, 1).toUpperCase()}</span><span class="uname">{me.username}</span>
      </button>
      {#if menuOpen}
        <div class="menu panel stack" id="account-menu" data-testid="account-menu">
          <span class="muted small-text">Signed in as <b>{me.username}</b>{me.is_admin ? " (admin)" : ""}</span>
          <a href="#/" onclick={() => (menuOpen = false)}>Your campaigns</a>
          <a href="#/account" onclick={() => (menuOpen = false)} data-testid="account-link">Change password</a>
          <button class="small" onclick={logout} data-testid="logout">Log out</button>
        </div>
      {/if}
    </div>
  {/if}
</header>

<main>
  {#if !ready}
    <p class="muted">Loading…</p>
  {:else if resetCode}
    <Reset code={resetCode} onDone={loadMe} />
  {:else if inviteCode}
    <Invite code={inviteCode} {me} onDone={loadMe} />
  {:else if !me}
    <Login onDone={loadMe} />
  {:else if route === "/account"}
    <Account {me} />
  {:else if campaignId && printQuery !== null}
    <PrintPage campaign={campaignId} query={printQuery} />
  {:else if campaignId}
    <CampaignPage id={campaignId} />
  {:else}
    <Campaigns {me} />
  {/if}
</main>
<ConfirmHost />

<style>
  .app-head { display: flex; align-items: center; gap: var(--s3); padding: var(--s1) var(--s4); min-height: 2.75rem;
              border-bottom: 1px solid var(--hairline); background: var(--surface); }
  .brand { display: inline-flex; align-items: center; gap: var(--s2); text-decoration: none; color: var(--brass); flex: none; }
  .word { font-size: var(--fs-md); letter-spacing: 0.02em; font-weight: 700; }
  .mark { display: block; }
  .metal { fill: none; stroke: var(--brass); stroke-width: 1.5; stroke-linejoin: round; stroke-linecap: round; }
  .glass { fill: var(--ember); stroke: var(--brass); stroke-width: 1.3; }
  .flame { fill: var(--focus); }
  .crumbs { display: flex; align-items: baseline; gap: var(--s2); min-width: 0; flex: 1; font-size: var(--fs-sm); }
  .crumbs a { color: var(--muted); text-decoration: none; }
  .crumbs a:hover { color: var(--text); text-decoration: underline; }
  .sep { color: var(--muted); }
  .here { color: var(--text); font-size: var(--fs-base); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; min-width: 0; }
  .account { position: relative; flex: none; }
  .who { display: inline-flex; align-items: center; gap: var(--s2); color: var(--text); }
  .initial { display: inline-grid; place-items: center; width: 1.6rem; height: 1.6rem; border-radius: 50%;
             background: var(--raised); border: 1px solid var(--control); color: var(--brass); font-weight: 700; font-size: var(--fs-sm); }
  .menu { position: absolute; right: 0; top: calc(100% + var(--s1)); z-index: 40; min-width: 13rem; gap: var(--s2);
          box-shadow: var(--shadow-float); padding: var(--s3); }
  main { padding: var(--s4); max-width: 1180px; margin: 0 auto; }
  /* phones (T6.14): one line, the mark without its word, the campaign's name in the crumb */
  @media (max-width: 600px) {
    .app-head { padding: 0 var(--s3); gap: var(--s2); min-height: 0; height: 3rem; }
    .word, .uname, .crumbs:has(.here) a, .crumbs:has(.here) .sep { display: none; }
    .here { font-size: var(--fs-md); }
  }
</style>
