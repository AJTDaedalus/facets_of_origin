<script lang="ts">
  // Your account (T6.40): change your password with the one you have. Your other sessions end; this one stays.
  import { api, setToken } from "../lib/api";

  let { me }: { me: { username: string } } = $props();
  let current = $state("");
  let next = $state("");
  let again = $state("");
  let error = $state("");
  let done = $state(false);

  async function submit(e: SubmitEvent) {
    e.preventDefault();
    error = ""; done = false;
    if (next !== again) { error = "the two new passwords don't match"; return; }
    try {
      const r = await api("POST", "/api/auth/password", { current, new: next });
      setToken(r.token);
      current = ""; next = ""; again = ""; done = true;
    } catch (err) { error = (err as Error).message; }
  }
</script>

<div class="panel stack account" data-testid="account-page">
  <h2 class="serif">Your account</h2>
  <p class="muted">Signed in as <b>{me.username}</b>.</p>
  <form class="stack" onsubmit={submit}>
    <h3>Change your password</h3>
    <label class="field">Current password <input type="password" bind:value={current} autocomplete="current-password" data-testid="pw-current" /></label>
    <label class="field">New password <input type="password" placeholder="8 or more characters" bind:value={next}
           autocomplete="new-password" data-testid="pw-new" /></label>
    <label class="field">New password again <input type="password" bind:value={again} autocomplete="new-password" data-testid="pw-again" /></label>
    <button class="primary" disabled={!current || next.length < 8 || !again} data-testid="pw-change">Change password</button>
  </form>
  {#if done}<p class="ok" role="status" data-testid="pw-done">Your password is changed. Other devices will need to sign in again.</p>{/if}
  {#if error}<p class="error" role="alert" data-testid="pw-error">{error}</p>{/if}
</div>

<style>
  .account { max-width: 420px; margin: 2rem auto; }
  h3 { margin: 0; font-size: var(--fs-md); }
  .ok { color: var(--verdigris); }
</style>
