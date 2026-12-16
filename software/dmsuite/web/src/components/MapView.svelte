<script lang="ts">
  import { untrack } from "svelte";
  // The table's map (TASKS T2.4-T2.8), drawn in SVG (DECISIONS P2-D1): the scene image and grid, tokens,
  // drawings, a ruler and pings, with pan and zoom. GMs also get the map library and the scene list, and
  // choose what everyone, or one player, is shown. Positions from the server are in squares.
  import { api, ApiError } from "../lib/api";
  import { assetUrl } from "../lib/assets";
  import { feetBetween, freeSquare, snap, tokenLabel, type Rule } from "../lib/geometry";
  import type { Roller } from "../lib/fmt";
  import TokenPanel from "./TokenPanel.svelte";
  import Initiative from "./Initiative.svelte";

  type Member = { user_id: number; username: string; role: string };
  type Scene = { id: number; name: string; asset: string; width: number; height: number; grid: number;
                 cols: number; rows: number; source?: string };
  type Point = { scene: number; x: number; y: number; user: number; at: number };
  let { campaign, isGm, members, changes, me, send, point, roll }:
    { campaign: number; isGm: boolean; members: Member[]; changes: number; me: number;
      send: (m: Record<string, unknown>) => Promise<void>; point: Point | null; roll: Roller } = $props();

  let tokens = $state<any[]>([]);
  let drawings = $state<any[]>([]);
  let diagonals = $state<Rule>("five");
  let tool = $state<"move" | "ruler" | "draw" | "ping" | "fog">("move");
  let selected = $state<number | null>(null);
  let penColor = $state("#d03030");
  let gmLayer = $state(false);
  let pings = $state<Point[]>([]);
  let art = $state<Record<string, string>>({});
  let initiative = $state<any>(null);
  let fog = $state<{ enabled: boolean; revealed: any } | null>(null);
  let fogBox = $state<{ x1: number; y1: number; x2: number; y2: number; hide: boolean } | null>(null);
  // GeoJSON polygons in squares, as one SVG path in map pixels; even-odd filling keeps holes open
  function fogPath(g: any, px: number): string {
    if (!g) return "";
    const polys = g.type === "Polygon" ? [g.coordinates] : g.type === "MultiPolygon" ? g.coordinates
      : g.type === "GeometryCollection" ? g.geometries.flatMap((x: any) => x.type === "Polygon" ? [x.coordinates] : x.type === "MultiPolygon" ? x.coordinates : []) : [];
    return polys.map((rings: number[][][]) => rings.map((ring) =>
      "M" + ring.map(([x, y]) => `${x * px},${y * px}`).join("L") + "Z").join("")).join("");
  }
  async function setFog(body: object) {
    error = "";
    try { await api("POST", `/api/campaigns/${campaign}/scenes/${scene!.id}/fog`, body); }
    catch (e) { error = (e as Error).message; }
  }
  const turnToken = $derived(initiative?.active ? initiative.entries.find((e: any) => e.id === initiative.current)?.token ?? null : null);
  // the turn buttons follow the server: a player acts for their own PC token (review N12)
  const mineToken = (id: number | null) => {
    const t = id === null ? undefined : tokens.find((x) => x.id === id);
    return !!t && t.kind === "pc" && (t.controllers ?? []).includes(me);
  };
  const sel = $derived(tokens.find((t) => t.id === selected) ?? null);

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
      // a reload mid-drag still applies; the dragged token keeps following the pointer, and a drag of a
      // token that has gone (removed, hidden) stops (review K6)
      tokens = t.tokens;
      settleClaims();
      if (dragTok && !tokens.some((x) => x.id === dragTok!.id)) dragTok = null;
      if (selected !== null && !tokens.some((x) => x.id === selected)) selected = null;
      drawings = t.drawings; diagonals = t.diagonals; initiative = t.initiative; fog = t.fog ?? null;
      for (const tk of t.tokens) if (tk.art && !art[tk.art])
        assetUrl(campaign, tk.art).then((u) => (art = { ...art, [tk.art]: u })).catch(() => {});
      if (scene && fresh) fit();
      if (scene) {
        const url = await assetUrl(campaign, scene.asset);
        if (mine === loadSeq) image = url;
      }
      if (isGm) {
        const [sc, lib, ch] = await Promise.all([api("GET", `/api/campaigns/${campaign}/scenes`),
                                                 api("GET", `/api/campaigns/${campaign}/map-library`),
                                                 api("GET", `/api/campaigns/${campaign}/characters`)]);
        if (mine === loadSeq) { scenes = sc; library = lib; chars = ch; }
      }
    } catch (e) { if (mine === loadSeq) error = (e as Error).message; }
  }
  let timer: ReturnType<typeof setTimeout> | null = null;
  $effect(() => {
    changes; preview;
    if (timer) clearTimeout(timer);
    timer = setTimeout(load, 40);          // a burst of table events makes one reload
  });

  // pings from anyone shown this scene fade after two seconds
  $effect(() => {
    const p = point;
    // untracked: otherwise removing the ping, or any change of scene, re-runs this and adds it back (F2)
    untrack(() => {
      if (!p || !scene || p.scene !== scene.id || pings.some((q) => q.at === p.at)) return;
      pings = [...pings, p];
      // by key: the array holds Svelte's proxy of p, never p itself
      setTimeout(() => (pings = pings.filter((q) => q.at !== p.at)), 2000);
    });
  });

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
  // a token being dragged: where it started and where its centre is now, in squares
  let dragTok = $state<{ id: number; sx: number; sy: number; cx: number; cy: number; size: number } | null>(null);
  let ruler = $state<{ x1: number; y1: number; x2: number; y2: number } | null>(null);
  let pen = $state<number[][] | null>(null);
  const sq = (ev: PointerEvent) => { const p = toMap(ev); return { x: p.x / scene!.grid, y: p.y / scene!.grid }; };
  const canMove = (t: any) => isGm || (t.controllers ?? []).includes(me);

  function down(ev: PointerEvent) {
    if (!scene || ev.button !== 0) return;
    const at = sq(ev);
    (ev.currentTarget as Element).setPointerCapture(ev.pointerId);
    if (tool === "ruler") { ruler = { x1: at.x, y1: at.y, x2: at.x, y2: at.y }; return; }
    if (tool === "draw") { pen = [[Math.min(scene.cols, Math.max(0, at.x)), Math.min(scene.rows, Math.max(0, at.y))]]; return; }
    if (tool === "fog" && isGm) { fogBox = { x1: at.x, y1: at.y, x2: at.x, y2: at.y, hide: ev.shiftKey }; return; }
    if (tool === "ping") { send({ type: "point", scene: scene.id, x: at.x, y: at.y }).catch(() => {}); return; }
    const hit = [...tokens].reverse().find((t) => at.x >= t.x && at.x <= t.x + t.size && at.y >= t.y && at.y <= t.y + t.size);
    if (hit) {
      selected = hit.id;
      if (canMove(hit)) {
        dragTok = { id: hit.id, sx: hit.x, sy: hit.y, cx: hit.x + hit.size / 2, cy: hit.y + hit.size / 2, size: hit.size };
        return;
      }
    } else selected = null;
    drag = { x: ev.clientX, y: ev.clientY, vx, vy, k: toMap(ev).k };
  }
  function move(ev: PointerEvent) {
    if (ruler) { const at = sq(ev); ruler = { ...ruler, x2: at.x, y2: at.y }; return; }
    if (fogBox) { const at = sq(ev); fogBox = { ...fogBox, x2: at.x, y2: at.y }; return; }
    if (pen) { const raw = sq(ev);                // keep the stroke on the map (review K7)
               const at = { x: Math.min(scene!.cols, Math.max(0, raw.x)), y: Math.min(scene!.rows, Math.max(0, raw.y)) };
               const last = pen[pen.length - 1];
               if (Math.hypot(at.x - last[0], at.y - last[1]) > 0.08 && pen.length < 1999) pen = [...pen, [at.x, at.y]]; return; }
    if (dragTok) { const at = sq(ev); dragTok = { ...dragTok, cx: at.x, cy: at.y }; return; }
    if (!drag) return;
    vx = drag.vx - (ev.clientX - drag.x) * drag.k;
    vy = drag.vy - (ev.clientY - drag.y) * drag.k;
  }
  async function up(ev: PointerEvent) {
    drag = null;
    ruler = null;
    if (fogBox) {
      const b = fogBox; fogBox = null;
      // whole squares, so revealed areas line up with the grid
      const r = [Math.floor(Math.min(b.x1, b.x2)), Math.floor(Math.min(b.y1, b.y2)),
                 Math.ceil(Math.max(b.x1, b.x2)), Math.ceil(Math.max(b.y1, b.y2))];
      if (r[2] > r[0] && r[3] > r[1]) await setFog(b.hide ? { hide: r } : { reveal: r });
      return;
    }
    if (pen) {
      const pts = pen; pen = null;
      if (pts.length >= 2) {
        try { await api("POST", `/api/campaigns/${campaign}/scenes/${scene!.id}/drawings`,
                        { points: pts, color: penColor, layer: isGm && gmLayer ? "gm" : "token" }); }
        catch (e) { error = (e as Error).message; }
      }
      return;
    }
    if (dragTok && scene) {
      const d = dragTok;
      const to = snap(d.cx, d.cy, d.size, ev.altKey, scene.cols, scene.rows);
      tokens = tokens.map((t) => (t.id === d.id ? { ...t, x: to.x, y: to.y } : t));
      dragTok = null;
      if (to.x !== d.sx || to.y !== d.sy) {
        try { await api("PATCH", `/api/campaigns/${campaign}/tokens/${d.id}`, { x: to.x, y: to.y }); }
        catch (e) { error = (e as Error).message; load(); }
      }
    }
  }
  const dragFeet = $derived(dragTok ? feetBetween(dragTok.sx + dragTok.size / 2, dragTok.sy + dragTok.size / 2,
                                                  dragTok.cx, dragTok.cy, diagonals) : 0);

  async function eraseMine() {
    const mineD = drawings.filter((d) => d.by === me);
    const last = mineD[mineD.length - 1];
    if (last) await api("DELETE", `/api/campaigns/${campaign}/scenes/${scene!.id}/drawings/${last.id}`);
  }
  async function clearAll() {
    if (confirm("Clear every drawing on this scene?")) await api("DELETE", `/api/campaigns/${campaign}/scenes/${scene!.id}/drawings`);
  }

  // --- adding tokens (GMs) ----------------------------------------------------------------------------
  let chars = $state<any[]>([]);
  let mq = $state("");
  let mhits = $state<any[]>([]);
  let addHidden = $state(false);
  let markerName = $state("");
  async function searchMonsters() {
    mhits = mq.trim() ? await api("GET", `/api/campaigns/${campaign}/compendium?kind=monster&limit=8&q=${encodeURIComponent(mq)}`) : [];
  }
  // Squares promised to adds still on their way: two quick adds otherwise land on one square, because the
  // second picks its spot before the reload that shows the first. A claim lasts until a loaded token list
  // has a token there (a load can return early when a newer one replaces it), or until the add fails.
  // Claims also lapse after ten seconds or on a scene change, so one that never shows can't block a square (X3).
  const claimed = new Map<string, number>();
  function settleClaims() {
    for (const t of tokens) claimed.delete(`${Math.floor(t.x)},${Math.floor(t.y)}`);
    for (const [k, at] of claimed) if (Date.now() - at > 10000) claimed.delete(k);
  }
  // by id: `scene` is a new object on every reload, and clearing on each reload is the race over again
  const sceneId = $derived(scene?.id ?? null);
  $effect(() => { sceneId; claimed.clear(); });
  async function addToken(body: Record<string, unknown>) {
    if (!scene) return;
    error = "";
    const cx = Math.floor((vx + vw / 2) / scene.grid), cy = Math.floor((vy + vh / 2) / scene.grid);
    settleClaims();
    const taken = new Set<string>(claimed.keys());
    for (const t of tokens) for (let i = 0; i < Math.max(1, t.size); i++) for (let j = 0; j < Math.max(1, t.size); j++)
      taken.add(`${Math.floor(t.x) + i},${Math.floor(t.y) + j}`);
    const spot = freeSquare(cx, cy, taken, scene.cols, scene.rows);
    const key = `${spot.x},${spot.y}`;
    claimed.set(key, Date.now());
    try {
      await api("POST", `/api/campaigns/${campaign}/tokens`, { scene: scene.id, x: spot.x, y: spot.y, hidden: addHidden, ...body });
      await load();
    } catch (e) { error = (e as Error).message; claimed.delete(key); }
  }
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
        {#if scene}
          <h4>Add tokens</h4>
          <label class="row small-text"><input type="checkbox" bind:checked={addHidden} data-testid="add-hidden" /> add hidden</label>
          {#each chars as c (c.id)}
            <button class="small ghost name" onclick={() => addToken({ kind: "pc", character: c.id })} data-testid="add-pc">+ {c.name}</button>
          {/each}
          <input placeholder="Monster, e.g. goblin" bind:value={mq} oninput={searchMonsters} data-testid="add-monster-q" />
          {#each mhits as h (h.slug)}
            <button class="small ghost name" onclick={() => addToken({ kind: "monster", monster: h.slug })} data-testid="add-monster">+ {h.name}</button>
          {/each}
          <div class="row"><input placeholder="Marker name" bind:value={markerName} />
            <button class="small" disabled={!markerName.trim()} onclick={() => addToken({ kind: "marker", name: markerName })}>+</button></div>
        {/if}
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
        {#each [["move", "Move"], ["ruler", "Ruler"], ["draw", "Draw"], ["ping", "Ping"], ...(isGm ? [["fog", "Fog"]] : [])] as [k, l]}
          <button class="small" class:ghost={tool !== k} onclick={() => (tool = k as any)} data-testid={`tool-${k}`}>{l}</button>
        {/each}
        {#if tool === "draw"}
          <input type="color" bind:value={penColor} title="Pen colour" />
          {#if isGm}<label class="row small-text"><input type="checkbox" bind:checked={gmLayer} /> GM layer</label>{/if}
          <button class="ghost small" onclick={eraseMine}>Undo my last</button>
          {#if isGm}<button class="ghost small" onclick={clearAll}>Clear all</button>{/if}
        {/if}
        {#if tool === "fog" && isGm}
          <label class="row small-text"><input type="checkbox" checked={fog?.enabled ?? false}
                 onchange={(e) => setFog({ enabled: (e.target as HTMLInputElement).checked })} data-testid="fog-on" /> fog on</label>
          <button class="ghost small" onclick={() => setFog({ all: "reveal" })}>Reveal all</button>
          <button class="ghost small" onclick={() => setFog({ all: "hide" })}>Hide all</button>
          <span class="muted small-text">drag to reveal, Shift-drag to hide</span>
        {/if}
        {#if ruler}<span class="feet" data-testid="ruler-feet">{feetBetween(ruler.x1, ruler.y1, ruler.x2, ruler.y2, diagonals)} ft</span>{/if}
        {#if dragTok}<span class="feet" data-testid="drag-feet">{dragFeet} ft</span>{/if}
      </div>
      <svg bind:this={svg} viewBox={`${vx} ${vy} ${vw} ${vh}`} data-testid="map" role="application"
           onwheel={wheel} onpointerdown={down} onpointermove={move} onpointerup={up} onpointercancel={up}>
        <defs>
          <pattern id="grid-{campaign}" width={scene.grid} height={scene.grid} patternUnits="userSpaceOnUse">
            <path d={`M ${scene.grid} 0 L 0 0 0 ${scene.grid}`} fill="none" stroke="rgba(0,0,0,0.25)" stroke-width="1" />
          </pattern>
        </defs>
        {#if image}<image href={image} x="0" y="0" width={scene.width} height={scene.height} data-testid="map-image" />{/if}
        {#if fog?.enabled}
          <mask id={`fogmask-${campaign}`}>
            <rect x="0" y="0" width={scene.width} height={scene.height} fill="white" />
            <path d={fogPath(fog.revealed, scene.grid)} fill="black" fill-rule="evenodd" />
          </mask>
          <rect x="0" y="0" width={scene.width} height={scene.height} fill="#0b0b10" opacity={isGm ? 0.5 : 1}
                mask={`url(#fogmask-${campaign})`} pointer-events="none" data-testid="fog" />
        {/if}
        <rect x="0" y="0" width={scene.width} height={scene.height} fill={`url(#grid-${campaign})`} pointer-events="none" />
        {#each drawings as d (d.id)}
          <polyline points={d.points.map((p: number[]) => `${p[0] * scene!.grid},${p[1] * scene!.grid}`).join(" ")}
                    fill="none" stroke={d.color} stroke-width={d.width * scene.grid} stroke-linecap="round" stroke-linejoin="round"
                    stroke-dasharray={d.layer === "gm" ? `${scene.grid / 4} ${scene.grid / 6}` : undefined} data-testid="drawing" />
        {/each}
        {#if pen}<polyline points={pen.map((p) => `${p[0] * scene!.grid},${p[1] * scene!.grid}`).join(" ")} fill="none"
                           stroke={penColor} stroke-width={0.08 * scene.grid} stroke-linecap="round" />{/if}
        {#each tokens as t (t.id)}
          {@const g = scene.grid}
          {@const pos = dragTok && dragTok.id === t.id ? { x: dragTok.cx - t.size / 2, y: dragTok.cy - t.size / 2 } : t}
          {@const r = (t.size * g) / 2}
          <g transform={`translate(${pos.x * g + r} ${pos.y * g + r})`} class="tok" class:hidden-tok={t.hidden}
             class:gm-tok={t.layer === "gm"} data-testid="token" data-name={t.name} data-id={t.id}>
            {#if t.art && art[t.art]}
              <clipPath id={`clip-${t.id}`}><circle r={r * 0.92} /></clipPath>
              <image href={art[t.art]} x={-r} y={-r} width={2 * r} height={2 * r} clip-path={`url(#clip-${t.id})`} />
            {:else}
              <circle r={r * 0.92} fill={t.color} />
              <text text-anchor="middle" dominant-baseline="central" font-size={r * 0.8} fill="#fff">{tokenLabel(t.name)}</text>
            {/if}
            {#if t.id === turnToken}<circle r={r * 1.12} fill="none" stroke="#ffd84a" stroke-width={g * 0.1}
                                            stroke-dasharray={`${g / 6} ${g / 10}`} data-testid="turn-ring" />{/if}
            <circle r={r * 0.92} fill="none" stroke={t.id === selected ? "#ffd84a" : "#111"} stroke-width={t.id === selected ? g * 0.08 : g * 0.04} />
            {#if t.hp !== undefined && t.hp !== null && t.hp_max}
              <rect x={-r * 0.8} y={r * 0.78} width={r * 1.6} height={g * 0.12} fill="#300" />
              <rect x={-r * 0.8} y={r * 0.78} width={r * 1.6 * Math.max(0, Math.min(1, t.hp / t.hp_max))} height={g * 0.12}
                    fill={t.hp * 2 <= t.hp_max ? "#d33" : "#3b3"} data-testid="hp-bar" />
            {:else if t.health}
              <circle r={r * 0.98} fill="none" stroke-width={g * 0.05}
                      stroke={t.health === "unhurt" ? "#3b3" : t.health === "hurt" ? "#cc3" : t.health === "bloodied" ? "#d33" : "#555"} />
            {/if}
            {#if (t.conditions ?? []).length}<circle cx={r * 0.7} cy={-r * 0.7} r={g * 0.13} fill="#7a3fb0" />{/if}
            <title>{t.name}{t.health ? ` (${t.health})` : ""}</title>
          </g>
        {/each}
        {#if fogBox}
          <rect x={Math.min(fogBox.x1, fogBox.x2) * scene.grid} y={Math.min(fogBox.y1, fogBox.y2) * scene.grid}
                width={Math.abs(fogBox.x2 - fogBox.x1) * scene.grid} height={Math.abs(fogBox.y2 - fogBox.y1) * scene.grid}
                fill={fogBox.hide ? "rgba(0,0,0,0.4)" : "rgba(255,216,74,0.25)"} stroke="#ffd84a" />
        {/if}
        {#if ruler}
          <line x1={ruler.x1 * scene.grid} y1={ruler.y1 * scene.grid} x2={ruler.x2 * scene.grid} y2={ruler.y2 * scene.grid}
                stroke="#ffd84a" stroke-width={scene.grid * 0.06} stroke-dasharray={`${scene.grid / 5}`} />
        {/if}
        {#each pings as p (p.at)}
          <circle cx={p.x * scene.grid} cy={p.y * scene.grid} r={scene.grid * 0.6} class="ping" fill="none"
                  stroke="#ffd84a" stroke-width={scene.grid * 0.08} data-testid="ping" />
        {/each}
      </svg>
      <div class="under">
        {#if sel}<TokenPanel {campaign} token={sel} {isGm} {me} changed={load} {roll}
                               targets={tokens.filter((t) => t.id !== sel.id && t.kind !== "pc" && !t.hidden && t.layer !== "gm" && !t.fogged)
                                         .map((t) => t.name)} />{/if}
        {#if initiative && (isGm || initiative.entries.length)}
          <Initiative {campaign} state={initiative} {isGm} mine={mineToken} {tokens} changed={load} />{/if}
      </div>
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
  .feet { font-weight: 600; color: var(--accent); }
  .under { display: flex; gap: 0.75rem; align-items: flex-start; flex-wrap: wrap; }
  .under > :global(*) { flex: 1; min-width: 240px; }
  .tok { cursor: pointer; }
  .hidden-tok { opacity: 0.45; }
  .gm-tok circle { stroke-dasharray: 4 3; }
  .ping { animation: ping 2s ease-out forwards; transform-box: fill-box; transform-origin: center; }
  @keyframes ping { from { opacity: 1; transform: scale(0.3); } to { opacity: 0; transform: scale(1.6); } }
  h4 { margin: 0.4rem 0 0.1rem; }
  @media (max-width: 760px) { .mapwrap { flex-direction: column; } .gm { width: auto; } }
</style>
