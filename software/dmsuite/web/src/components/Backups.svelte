<script lang="ts">
  // The server's backups, for its admin (T7.11): when the last one was taken, and one more now.
  import { api } from "../lib/api";

  type Status = { on: boolean; daily: boolean; folder: string | null; keep: number; problem: string | null;
                  last: { name: string; at: string; size: number } | null };
  let s = $state<Status | null>(null);
  let busy = $state(false);
  let error = $state("");
  api("GET", "/api/admin/backups").then((r: Status) => (s = r)).catch((e) => (error = (e as Error).message));
  async function now() {
    busy = true; error = "";
    try { s = await api("POST", "/api/admin/backups"); }
    catch (e) { error = (e as Error).message; }
    finally { busy = false; }
  }
  const size = (n: number) => n < 1024 * 1024 ? `${Math.max(1, Math.round(n / 1024))} KB` : `${(n / 1024 / 1024).toFixed(1)} MB`;
  const old = $derived(!!s?.last && Date.now() - Date.parse(s.last.at) > 3 * 24 * 3600 * 1000);
</script>

{#if s || error}
  <section class="panel stack backups" aria-labelledby="backups-h" data-testid="backups">
    <h3 id="backups-h">Backups</h3>
    {#if s && !s.on}
      <p class="warn">Turned off on this server: DMSUITE_BACKUP_DIR is empty.</p>
    {:else if s}
      <p data-testid="backup-last" class:warn={old}>{s.last ? `Last backup ${new Date(s.last.at).toLocaleString()} (${size(s.last.size)})` : "No backup yet"}.
        <span class="muted">{s.daily ? `One a day while the server runs, keeping ${s.keep}.` : "Daily backups are off."}</span></p>
      {#if s.folder}<p class="muted small-text path" title={s.folder}>In {s.folder}</p>{/if}
      <button class="small" disabled={busy} onclick={now} data-testid="backup-now">{busy ? "Backing up…" : "Back up now"}</button>
    {/if}
    {#if s?.problem && !error}<p class="error">The last try failed: {s.problem}</p>{/if}
    {#if error}<p class="error" role="alert">{error}</p>{/if}
  </section>
{/if}

<style>
  .backups { margin-top: var(--s4); gap: var(--s2); align-items: flex-start; }
  h3, p { margin: 0; }
  .warn { color: var(--brass); }
  .path { overflow-wrap: anywhere; }
</style>
