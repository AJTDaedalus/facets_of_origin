<script lang="ts">
  // The table's map (TASKS T2.4), drawn in SVG (DECISIONS P2-D1): the scene image, its grid, pan and zoom.
  // GMs also get the map library and the scene list, and choose what everyone, or one player, is shown.
  import { api, ApiError } from "../lib/api";
  import { assetUrl } from "../lib/assets";

  type Member = { user_id: number; username: string; role: string };
  type Scene = { id: number; name: string; asset: string; width: number; height: number; grid: number;
                 cols: number; rows: number; source?: string };
  let { campaign, isGm, members, changes }: { campaign: number; isGm: boolean; members: Member[]; changes: number } = $props();

  let scene = $state<Scene | null>(null);
  let active = $state<number | null>(null);
  let overrides = $state<Record<string, number>>({});
  let preview = $state<number | null>(null);
  let scenes = $state<Scene[]>([]);
  let library = $state<{ path: string; imported: boolean }[]>([]);
  let image = $state("");
  let error = $state("");
  let gridPx = $state(70);
  let forUser = $state("");
  let showScenes = $state(true);

  // the view box, in map pixels
  let vx = $state(0), vy = $state(0), vw = $state(1), vh = $state(1);
  let svg: SVGSVGElement | undefined = $state();

  const players = $derived(members.filter((m) => m.role === "player" || m.role === "spectator"));
  const sceneName = (id: number | null | undefined) => scenes.find((s) => s.id === id)?.name ?? "nothing";

  // Only the newest load may change what's on screen (review S6). The old image is dropped as soon as the
  // scene changes, so a new scene never shows the last one's picture (S5).
  let loadSeq = 0;
  async function load() {
    const mine = ++loadSeq;
    error = "";
    try {
      let t;
      try {
        t = await api("GET", `/api/campaigns/${campaign}/table${isGm && preview !== null ? `?scene=${preview}` : ""}`);
      } catch (e) {
        if (isGm && preview !== null && (e as ApiError).status === 404) { preview = null; return; }   // S7
        throw e;
      }
      if (mine !== loadSeq) return;
      const fresh = !scene || !t.scene || scene.id !== t.scene.id || scene.asset !== t.scene.asset;
      if (fresh) image = "";
      scene = t.scene;
      if (isGm) { active = t.active; overrides = t.overrides; }
      if (scene && fresh) fit();
      if (scene) {
        const url = await assetUrl(campaign, scene.asset);
        if (mine === loadSeq) image = url;
      }
      if (isGm) {
        const [sc, lib] = await Promise.all([api("GET", `/api/campaigns/${campaign}/scenes`),
                                             api("GET", `/api/campaigns/${campaign}/map-library`)]);
        if (mine === loadSeq) { scenes = sc; library = lib; }
      }
    } catch (e) { if (mine === loadSeq) error = (e as Error).message; }
  }
  $effect(() => { changes; preview; load(); });

  function fit() {
    if (!scene) return;
    vx = 0; vy = 0; vw = scene.width; vh = scene.height;
  }

  async function importMap(path: string) {
    error = "";
    const image = !/\.(dd2vtt|uvtt)$/i.test(path);
    try {
      await api("POST", `/api/campaigns/${campaign}/scenes`, image ? { source: path, grid: gridPx } : { source: path });
      await load();
    } catch (e) { error = (e as Error).message; }
  }

  async function activate(id: number | null, user?: number) {
    error = "";
    try {
      await api("POST", `/api/campaigns/${campaign}/table/activate`, user ? { scene: id, user } : { scene: id });
      preview = null;
      await load();
    } catch (e) { error = (e as Error).message; }
  }

  async function remove(id: number) {
    if (!confirm("Delete this scene? Its tokens and drawings go with it.")) return;
    await api("DELETE", `/api/campaigns/${campaign}/scenes/${id}`);
    if (preview === id) preview = null;
    await load();
  }

  // --- pan and zoom ---------------------------------------------------------------------------------
  function toMap(ev: { clientX: number; clientY: number }) {
    const r = svg!.getBoundingClientRect();
    const k = Math.max(vw / r.width, vh / r.height);           // preserveAspectRatio meet
    const ox = (r.width * k - vw) / 2, oy = (r.height * k - vh) / 2;
    return { x: vx - ox + (ev.clientX - r.left) * k, y: vy - oy + (ev.clientY - r.top) * k, k };
  }
  function wheel(ev: WheelEvent) {
    if (!scene) return;
    ev.preventDefault();
    const p = toMap(ev);
    const f = Math.min(4, Math.max(0.25, Math.exp(ev.deltaY * 0.0015)));
    zoomAt(p.x, p.y, f);
  }
  // zoom by f around a map point, between three squares across and four map widths (review S11)
  function zoomAt(x: number, y: number, f: number) {
    if (!scene) return;
    const nw = Math.min(scene.width * 4, Math.max(scene.grid * 3, vw * f));
    const s = nw / vw;
    vx = x - (x - vx) * s; vy = y - (y - vy) * s; vw = nw; vh = vh * s;
  }
  let drag: { x: number; y: number; vx: number; vy: number; k: number } | null = null;
  function down(ev: PointerEvent) {
    if (!scene || ev.button !== 0) return;
    const p = toMap(ev);
    drag = { x: ev.clientX, y: ev.clientY, vx, vy, k: p.k };
    (ev.currentTarget as Element).setPointerCapture(ev.pointerId);
  }
  function move(ev: PointerEvent) {
    if (!drag) return;
    vx = drag.vx - (ev.clientX - drag.x) * drag.k;
    vy = drag.vy - (ev.clientY - drag.y) * drag.k;
  }
  function up() { drag = null; }
  function zoom(f: number) { zoomAt(vx + vw / 2, vy + vh / 2, f); }
</script>

<div class="mapwrap">
  {#if isGm}
    <div class="panel gm stack" data-testid="scene-panel">
      <button class="ghost small" onclick={() => (showScenes = !showScenes)}>{showScenes ? "Hide scenes" : "Scenes"}</button>
      {#if showScenes}
        <p class="muted small-text">Everyone sees: <b data-testid="active-scene">{sceneName(active)}</b>
          {#if preview !== null}· you're previewing <b>{sceneName(preview)}</b>{/if}</p>
        {#each Object.entries(overrides) as [uid, sid]}
          <p class="muted small-text">{members.find((m) => String(m.user_id) === uid)?.username ?? uid} sees {sceneName(sid)}
            <button class="ghost small" onclick={() => activate(null, Number(uid))}>back to the table</button></p>
        {/each}
        <h4>Scenes</h4>
        {#each scenes as s (s.id)}
          <div class="row scene" data-testid="scene-row">
            <button class="ghost name" onclick={() => (preview = s.id)}>{s.name}</button>
            {#if s.id === active}<span class="tag">shown</span>
            {:else}<button class="small" onclick={() => activate(s.id)} data-testid="scene-activate">Show to all</button>{/if}
            <button class="ghost small" onclick={() => remove(s.id)} title="Delete">✕</button>
          </div>
        {/each}
        {#if scenes.length && players.length}
          <div class="row">
            <select bind:value={forUser} data-testid="scene-user">
              <option value="">Show the previewed scene to…</option>
              {#each players as p}<option value={String(p.user_id)}>{p.username}</option>{/each}
            </select>
            <button class="small" disabled={!forUser || !scene} onclick={() => activate(scene!.id, Number(forUser))}>Show</button>
          </div>
        {/if}
        <h4>Map library</h4>
        <label class="row small-text">Grid for images <input type="number" min="8" max="1024" bind:value={gridPx} /> px</label>
        {#each library as m (m.path)}
          <div class="row scene" data-testid="library-row">
            <span class="name small-text">{m.path}</span>
            <button class="small" class:ghost={m.imported} onclick={() => importMap(m.path)} data-testid="library-import">
              {m.imported ? "Import again" : "Import"}</button>
          </div>
        {/each}
        {#if !library.length}<p class="muted small-text">No map files under maps/ in the campaign folder.</p>{/if}
      {/if}
    </div>
  {/if}
  <div class="board">
    {#if scene}
      <div class="tools row">
        <span class="muted" data-testid="scene-name">{scene.name}</span>
        <button class="ghost small" onclick={() => zoom(0.8)}>+</button>
        <button class="ghost small" onclick={() => zoom(1.25)}>−</button>
        <button class="ghost small" onclick={fit}>Fit</button>
      </div>
      <svg bind:this={svg} viewBox={`${vx} ${vy} ${vw} ${vh}`} data-testid="map" role="application"
           onwheel={wheel} onpointerdown={down} onpointermove={move} onpointerup={up} onpointercancel={up}>
        <defs>
          <pattern id="grid-{campaign}" width={scene.grid} height={scene.grid} patternUnits="userSpaceOnUse">
            <path d={`M ${scene.grid} 0 L 0 0 0 ${scene.grid}`} fill="none" stroke="rgba(0,0,0,0.25)" stroke-width="1" />
          </pattern>
        </defs>
        {#if image}<image href={image} x="0" y="0" width={scene.width} height={scene.height} data-testid="map-image" />{/if}
        <rect x="0" y="0" width={scene.width} height={scene.height} fill={`url(#grid-${campaign})`} pointer-events="none" />
      </svg>
    {:else}
      <p class="muted empty" data-testid="no-scene">{isGm ? "No scene is shown. Import a map and show it to the table." : "The DM hasn't put a map on the table."}</p>
    {/if}
    {#if error}<p class="error">{error}</p>{/if}
  </div>
</div>

<style>
  .mapwrap { display: flex; gap: 0.75rem; align-items: flex-start; }
  .gm { width: 240px; flex: none; max-height: 70vh; overflow-y: auto; }
  .board { flex: 1; min-width: 0; }
  svg { width: 100%; height: 62vh; background: #222; border-radius: 6px; touch-action: none; cursor: grab; display: block; }
  .tools { gap: 0.3rem; margin-bottom: 0.3rem; }
  .scene { gap: 0.3rem; }
  .name { flex: 1; text-align: left; overflow: hidden; text-overflow: ellipsis; }
  .small { font-size: 0.8rem; padding: 0.15rem 0.5rem; }
  .small-text { font-size: 0.8rem; }
  .tag { font-size: 0.75rem; border: 1px solid var(--line); border-radius: 4px; padding: 0 0.3rem; }
  .empty { padding: 3rem 1rem; text-align: center; border: 1px dashed var(--line); border-radius: 6px; }
  input[type="number"] { width: 4.5rem; }
  h4 { margin: 0.4rem 0 0.1rem; }
  @media (max-width: 760px) { .mapwrap { flex-direction: column; } .gm { width: auto; } }
</style>
