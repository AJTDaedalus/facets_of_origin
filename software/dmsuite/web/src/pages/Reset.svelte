<script lang="ts">
  // A one-time password reset link from the DM (T6.40): it names the account, takes a new password once, and
  // signs the member in. The DM who made the link never sees the password.
  import { api, setToken } from "../lib/api";

  let { code, onDone }: { code: string; onDone: () => void } = $props();
  let who = $state<{ username: string; expires: string } | null>(null);
  let password = $state("");
  let again = $state("");
  let error = $state("");
  let checking = $state(true);

  $effect(() => {
    const c = code;
    checking = true; error = ""; who = null;
    api("POST", "/api/auth/reset/lookup", { code: c }).then((r) => (who = r))
      .catch((e) => (error = (e as Error).message)).finally(() => (checking = false));
  });

  async function submit(e: SubmitEvent) {
    e.preventDefault();
    error = "";
    if (password !== again) { error = "the two passwords don't match"; return; }
    try {
      const r = await api("POST", "/api/auth/reset", { code, password });
      setToken(r.token);
      location.hash = "/";
      onDone();
    } catch (err) { error = (err as Error).message; }
  }
</script>

<div class="panel stack reset" data-testid="reset-page">
  <h2 class="serif">Set a new password</h2>
  {#if checking}<p class="muted">Checking the link…</p>
  {:else if who}
    <form class="stack" onsubmit={submit}>
      <p>For <b data-testid="reset-user">{who.username}</b>. This link works once.</p>
      <label class="field">New password <input type="password" placeholder="8 or more characters" bind:value={password}
             autocomplete="new-password" data-testid="reset-password" /></label>
      <label class="field">Again <input type="password" bind:value={again} autocomplete="new-password" data-testid="reset-again" /></label>
      <button class="primary" disabled={password.length < 8 || !again} data-testid="reset-submit">Set password and sign in</button>
    </form>
  {/if}
  {#if error}<p class="error" role="alert" data-testid="reset-error">{error}</p>{/if}
</div>

<style>.reset { max-width: 380px; margin: 3rem auto; }</style>
