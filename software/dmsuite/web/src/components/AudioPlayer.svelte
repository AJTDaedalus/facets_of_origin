<script lang="ts">
  // Shared ambient audio (T5.6, DECISIONS P5-D3). Every browser plays the campaign's current track from the
  // server's start time, so a late joiner hears the same moment. Players know the track only by its hash.
  // Browsers block sound until a click, hence the Enable sound button. Volume and mute are per device.
  // The server moves the playlist on (review A1): this reports each track's length once it loads, and asks
  // for the state again when the track should have ended, whether or not this browser is playing it.
  import { onDestroy } from "svelte";
  import { api, token } from "../lib/api";

  let { campaign, changes = 0 }: { campaign: number; isGm?: boolean; changes?: number } = $props();

  type State = { playing: boolean; track: string | null; started: number | null; paused: number | null;
                 loop: boolean; now: number };
  let st = $state<State | null>(null);
  let el: HTMLAudioElement | undefined = $state();
  let blocked = $state(false);
  let status = $state("stopped");
  let error = $state("");
  let offset = 0;                                   // server time minus this clock, in seconds
  let current: { hash: string; url: string } | null = null;   // only the playing track is kept (review A3)
  const reported = new Set<string>();
  let endTimer: ReturnType<typeof setTimeout> | null = null;

  const stored = Number(localStorage.getItem("dmsuite.volume") ?? "0.6");
  let volume = $state(Number.isFinite(stored) ? Math.min(1, Math.max(0, stored)) : 0.6);    // review A14
  let muted = $state(localStorage.getItem("dmsuite.muted") === "1");
  $effect(() => { localStorage.setItem("dmsuite.volume", String(volume)); if (el) el.volume = volume; });
  $effect(() => { localStorage.setItem("dmsuite.muted", muted ? "1" : "0"); if (el) el.muted = muted; });

  const serverNow = () => Date.now() / 1000 + offset;

  let seq = 0;
  async function load() {
    const mine = ++seq;
    try {
      const t0 = Date.now() / 1000;
      const s: State = await api("GET", `/api/campaigns/${campaign}/audio/state`);
      if (mine !== seq) return;
      offset = s.now - (t0 + Date.now() / 1000) / 2;           // the midpoint of the round trip (review A15)
      st = s; error = "";
      await sync(mine);
    } catch (e) { if (mine === seq) error = (e as Error).message; }
  }
  $effect(() => { changes; load(); });

  function metadata(a: HTMLAudioElement): Promise<void> {
    return new Promise((ok) => {
      const done = () => { a.removeEventListener("loadedmetadata", done); a.removeEventListener("error", done); clearTimeout(t); ok(); };
      const t = setTimeout(done, 20000);
      a.addEventListener("loadedmetadata", done, { once: true });
      a.addEventListener("error", done, { once: true });
    });
  }

  // each step checks it's still the newest call, so an older one can't load a stale track (review A2)
  async function sync(mine: number) {
    if (!el || !st) return;
    if (endTimer) { clearTimeout(endTimer); endTimer = null; }
    if (!st.playing || !st.track) {
      el.pause(); status = st.playing ? "missing" : "stopped"; return;
    }
    if (current?.hash !== st.track) {
      const h = st.track;
      const res = await fetch(`/api/campaigns/${campaign}/audio/track/${h}`, { headers: { Authorization: `Bearer ${token() ?? ""}` } });
      if (!res.ok) throw new Error(`track ${res.status}`);
      const url = URL.createObjectURL(await res.blob());
      if (mine !== seq) { URL.revokeObjectURL(url); return; }
      const old = current;
      current = { hash: h, url };
      el.src = url;
      if (old) URL.revokeObjectURL(old.url);
      await metadata(el);
      if (mine !== seq) return;
    }
    if (el.error) { el.pause(); status = "can't play this file"; return; }            // review A12
    const dur = el.duration;
    if (Number.isFinite(dur) && dur > 0 && !reported.has(st.track)) {
      reported.add(st.track);
      api("POST", `/api/campaigns/${campaign}/audio/duration`, { track: st.track, seconds: dur }).catch(() => {});
    }
    const pos = st.paused ?? Math.max(0, serverNow() - (st.started ?? 0));
    if (Number.isFinite(dur) && dur > 0) {
      if (pos >= dur) { el.pause(); status = "ended"; endTimer = setTimeout(load, 1500); return; }
      if (st.paused === null) endTimer = setTimeout(load, (dur - pos) * 1000 + 300);
    }
    if (Math.abs(el.currentTime - pos) > 0.5) el.currentTime = pos;
    if (st.paused !== null) { el.pause(); status = "paused"; return; }
    try { await el.play(); blocked = false; status = "playing"; }
    catch { blocked = true; status = "blocked"; }
  }

  async function enable() { blocked = false; seq++; await sync(seq); }

  // A seek made before the file has buffered can land short, and clocks drift; when playback starts and
  // every few seconds after, a player more than half a second off the shared position is put back in step.
  function correct() {
    if (!el || !st?.playing || st.paused !== null || el.paused || current?.hash !== st.track) return;
    const pos = Math.max(0, serverNow() - (st.started ?? 0));
    const dur = el.duration;
    if (Number.isFinite(dur) && pos >= dur) return;
    if (Math.abs(el.currentTime - pos) > 0.5) el.currentTime = pos;
  }
  const drift = setInterval(correct, 5000);

  onDestroy(() => {
    clearInterval(drift);
    if (endTimer) clearTimeout(endTimer);
    if (current) URL.revokeObjectURL(current.url);
  });
</script>

<audio bind:this={el} data-testid="audio-el" preload="auto" onplaying={correct}></audio>
{#if st?.playing}
  <div class="panel row audio" data-testid="audio-player">
    <span class="muted small-text" data-testid="audio-status">{status === "blocked" ? "music is playing" : status}</span>
    {#if blocked}<button class="small" onclick={enable} data-testid="audio-enable">Enable sound</button>{/if}
    <button class="ghost small" onclick={() => (muted = !muted)} data-testid="audio-mute" title="Mute on this device">
      {muted ? "Unmute" : "Mute"}</button>
    <input type="range" min="0" max="1" step="0.05" bind:value={volume} aria-label="Volume" data-testid="audio-volume" />
    {#if error}<span class="error small-text">{error}</span>{/if}
  </div>
{/if}

<style>
  .audio { gap: 0.5rem; padding: 0.5rem 0.75rem; flex-wrap: wrap; }
  input[type="range"] { width: 7rem; }
</style>
