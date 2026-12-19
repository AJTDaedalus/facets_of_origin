<script lang="ts">
  import { api, setToken } from "../lib/api";

  let { onDone }: { onDone: () => void } = $props();
  let needsSetup = $state(false);
  let username = $state("");
  let password = $state("");
  let error = $state("");
  let busy = $state(false);

  api("GET", "/api/auth/status").then((s) => (needsSetup = s.needs_bootstrap));

  async function submit(e: SubmitEvent) {
    e.preventDefault();
    busy = true;
    error = "";
    try {
      const path = needsSetup ? "/api/auth/bootstrap" : "/api/auth/login";
      const r = await api("POST", path, { username, password });
      setToken(r.token);
      onDone();
    } catch (err) {
      error = (err as Error).message;
    } finally {
      busy = false;
    }
  }
</script>

<form class="panel stack" onsubmit={submit}>
  <h2>{needsSetup ? "Set up the DM account" : "Log in"}</h2>
  {#if needsSetup}<p class="muted">This is the first account on this server. It can create campaigns.</p>{/if}
  <label class="field">Username <input bind:value={username} autocomplete="username" data-testid="username" /></label>
  <label class="field">Password <input type="password" bind:value={password}
         autocomplete={needsSetup ? "new-password" : "current-password"} data-testid="password" /></label>
  <button class="primary" disabled={busy} data-testid="submit">{needsSetup ? "Create account" : "Log in"}</button>
  {#if error}<p class="error">{error}</p>{/if}
</form>

<style>form { max-width: 360px; margin: 3rem auto; }</style>
