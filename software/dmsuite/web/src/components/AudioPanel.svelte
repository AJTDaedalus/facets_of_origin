<script lang="ts">
  // The GM's audio panel (T5.6): the audio/ library, a scene's playlist and the play controls.
  import { api } from "../lib/api";

  let { campaign, changes = 0 }: { campaign: number; changes?: number } = $props();

  type Track = { path: string; size: number };
  let open = $state(false);
  let lib = $state<Track[]>([]);
  let scenes = $state<{ id: number; name: string }[]>([]);
  let sceneId = $state<number | null>(null);
  let tracks = $state<string[]>([]);
  let st = $state<any>({});
  let error = $state("");

  const name = (p: string) => p.replace(/^audio\//, "");

  let seq = 0;                                   // an older answer mustn't overwrite a newer one (review A5)
  async function loadAll() {
    const mine = ++seq;
    try {
      const [l, sc, s] = await Promise.all([api("GET", `/api/campaigns/${campaign}/audio`),
                                            api("GET", `/api/campaigns/${campaign}/scenes`),
                                            api("GET", `/api/campaigns/${campaign}/audio/state`)]);
      if (mine !== seq) return;
      lib = l; scenes = sc; st = s; error = "";
      if (sceneId === null || !sc.some((x: any) => x.id === sceneId)) {
        const t = await api("GET", `/api/campaigns/${campaign}/table`);
        sceneId = t.scene?.id ?? sc[0]?.id ?? null;
      }
      await loadPlaylist();
    } catch (e) { error = (e as Error).message; }
  }
  async function loadPlaylist() {
    const mine = seq;
    const t = sceneId === null ? [] : (await api("GET", `/api/campaigns/${campaign}/scenes/${sceneId}/playlist`)).tracks;
    if (mine === seq) tracks = t;
  }
  $effect(() => { changes; if (open) loadAll(); });

  async function save(next: string[]) {
    error = "";
    seq++;
    try { tracks = (await api("PUT", `/api/campaigns/${campaign}/scenes/${sceneId}/playlist`, { tracks: next })).tracks; }
    catch (e) { error = (e as Error).message; }
  }
  async function act(body: Record<string, unknown>) {
    error = "";
    try { st = await api("PUT", `/api/campaigns/${campaign}/audio/state`, body); }
    catch (e) { error = (e as Error).message; }
  }
  const move = (i: number, d: number) => {
    const t = [...tracks]; const j = i + d;
    if (j < 0 || j >= t.length) return;
    [t[i], t[j]] = [t[j], t[i]]; save(t);
  };
</script>

<div class="panel stack" data-testid="audio-panel">
  <button class="ghost small" onclick={() => (open = !open)} data-testid="audio-open">{open ? "Hide audio" : "Audio"}</button>
  {#if open}
    {#if st.path}<p class="small-text">Now: <b data-testid="audio-now">{name(st.path)}</b>{st.paused !== null ? " (paused)" : ""}</p>
    {:else}<p class="muted small-text">Nothing is playing.</p>{/if}
    <div class="row">
      <button class="small ghost" disabled={!st.path} onclick={() => act({ action: "previous" })} title="Previous">⏮</button>
      {#if st.path && st.paused === null}<button class="small" onclick={() => act({ action: "pause" })} data-testid="audio-pause">Pause</button>
      {:else if st.path}<button class="small" onclick={() => act({ action: "resume" })} data-testid="audio-resume">Resume</button>{/if}
      <button class="small ghost" disabled={!st.path} onclick={() => act({ action: "next" })} title="Next" data-testid="audio-next">⏭</button>
      <button class="small ghost" disabled={!st.path} onclick={() => act({ action: "stop" })} data-testid="audio-stop">Stop</button>
      <label class="row small-text"><input type="checkbox" checked={!!st.loop}
             onchange={(e) => act({ action: "loop", value: e.currentTarget.checked })} /> loop</label>
      <label class="row small-text"><input type="checkbox" checked={!!st.shuffle}
             onchange={(e) => act({ action: "shuffle", value: e.currentTarget.checked })} /> shuffle</label>
    </div>
    <label class="row small-text">Playlist of
      <select bind:value={sceneId} onchange={loadPlaylist} aria-label="Scene" data-testid="audio-scene">
        {#each scenes as s (s.id)}<option value={s.id}>{s.name}</option>{/each}
      </select></label>
    {#if sceneId === null}<p class="muted small-text">Import a map first: playlists belong to scenes.</p>{/if}
    {#each tracks as t, i (t + i)}
      <div class="row item" data-testid="playlist-row">
        <span class="small-text grow">{name(t)}</span>
        <button class="small" onclick={() => act({ action: "play", scene: sceneId, path: t, index: i })} data-testid="playlist-play">Play</button>
        <button class="ghost small" onclick={() => move(i, -1)} title="Up">↑</button>
        <button class="ghost small" onclick={() => save(tracks.filter((_, k) => k !== i))} title="Remove">✕</button>
      </div>
    {/each}
    {#if sceneId !== null}
      <h5>Library</h5>
      {#each lib as t (t.path)}
        <div class="row item" data-testid="audio-lib-row">
          <span class="small-text grow">{name(t.path)}</span>
          <button class="ghost small" onclick={() => save([...tracks, t.path])} data-testid="audio-add">Add</button>
        </div>
      {:else}<p class="muted small-text">No audio files under audio/ in the campaign folder (files over 50 MB and links out of the folder are left out).</p>{/each}
    {/if}
    {#if error}<p class="error small-text">{error}</p>{/if}
  {/if}
</div>

<style>
  .grow { flex: 1; min-width: 0; overflow-wrap: anywhere; }
  .item { gap: 0.3rem; }
  h5 { margin: 0.4rem 0 0; }
</style>
