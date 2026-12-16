<script lang="ts">
  import { api, setToken } from "../lib/api";

  let { code, me, onDone }: { code: string; me: { username: string } | null; onDone: () => void } = $props();
  let username = $state("");
  let password = $state("");
  let error = $state("");

  async function register(e: SubmitEvent) {
    e.preventDefault();
    error = "";
    try {
      const r = await api("POST", "/api/auth/register", { invite: code, username, password });
      setToken(r.token);
      location.hash = "/";
      onDone();
    } catch (err) { error = (err as Error).message; }
  }

  async function accept() {
    error = "";
    try {
      const r = await api("POST", `/api/invites/${code}/accept`);
      location.hash = `/campaign/${r.campaign_id}`;
    } catch (err) { error = (err as Error).message; }
  }
</script>

<div class="panel stack invite">
  <h2>You're invited</h2>
  {#if me}
    <p>Join this campaign as <strong>{me.username}</strong>?</p>
    <button onclick={accept} data-testid="accept">Join</button>
  {:else}
    <form class="stack" onsubmit={register}>
      <p class="muted">Pick a username and password for this server.</p>
      <input placeholder="Username" bind:value={username} autocomplete="username" data-testid="username" />
      <input placeholder="Password (8+ characters)" type="password" bind:value={password}
             autocomplete="new-password" data-testid="password" />
      <button data-testid="submit">Create account and join</button>
    </form>
  {/if}
  {#if error}<p class="error">{error}</p>{/if}
</div>

<style>.invite { max-width: 380px; margin: 3rem auto; }</style>
