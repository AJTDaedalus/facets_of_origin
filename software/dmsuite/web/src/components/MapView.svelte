<script lang="ts">
  import { untrack, type Snippet } from "svelte";
  import SavePanel from "./SavePanel.svelte";
  import MapLibrary from "./MapLibrary.svelte";
  import { aim, outline, type Draft as TplDraft, type Shape as TplShape } from "../lib/templates";
  // The table's map (TASKS T2.4-T2.8), drawn in SVG (DECISIONS P2-D1): the scene image and grid, tokens,
  // drawings, a ruler and pings, with pan and zoom. GMs also get the map library and the scene list, and
  // choose what everyone, or one player, is shown. Positions from the server are in squares.
  import { api, ApiError, token, upload } from "../lib/api";
  import { isPicture, mapProblem } from "../lib/uploads";
  import { markOf } from "../lib/conditions";
  import { ask } from "../lib/confirm.svelte";
  import { assetUrl } from "../lib/assets";
  import { feetBetween, freeSquare, snap, tokenLabel, type Rule } from "../lib/geometry";
  import type { AttackCover, Roller } from "../lib/fmt";
  import TokenPanel from "./TokenPanel.svelte";
  import MonsterBlock from "./MonsterBlock.svelte";
  import Initiative from "./Initiative.svelte";
  import { KIND_COLOR, nearestLight, nearestSeg, snapHalf, type Light, type Seg } from "../lib/walls";

  type Member = { user_id: number; username: string; role: string };
  type Scene = { id: number; name: string; asset: string; width: number; height: number; grid: number;
                 cols: number; rows: number; source?: string; light?: string; vision?: string;
                 offset_x?: number; offset_y?: number; show_grid?: boolean;
                 walls?: { segments: Seg[]; lights: Light[]; rev: string } };
  type Point = { scene: number; x: number; y: number; user: number; at: number };
  let { campaign, isGm, members, changes, me, send, point, roll, ownPcs = $bindable([]), mapChanges = 0,
        myTurn = $bindable(null), rail, guide }:
    { campaign: number; isGm: boolean; members: Member[]; changes: number; me: number;
      send: (m: Record<string, unknown>) => Promise<void>; point: Point | null; roll: Roller;
      ownPcs?: number[]; mapChanges?: number; myTurn?: { entry: string | number; name: string } | null; rail?: Snippet;
      guide?: { invite: () => void; characters: () => void } } = $props();

  let scene = $state<Scene | null>(null);
  let tokens = $state<any[]>([]);
  let drawings = $state<any[]>([]);
  let diagonals = $state<Rule>("five");
  let tool = $state<"move" | "ruler" | "draw" | "ping" | "fog" | "walls" | "template" | "spawn">("move");
  // area templates (T3.12): the stored ones, and one being placed (origin on pointer down, aim on drag)
  let templates = $state<any[]>([]);
  let saves = $state<any[]>([]);
  let tplShape = $state<TplShape>("sphere");
  let tplSize = $state(20);
  let tplWidth = $state(5);
  let tplDraft = $state<TplDraft | null>(null);
  const caughtBy = $derived(new Set(templates.flatMap((t) => t.hits ?? [])));
  async function removeTemplate(id: string) {
    error = "";
    try { await api("DELETE", `/api/campaigns/${campaign}/scenes/${scene!.id}/templates/${id}`); await load(); }
    catch (e) { error = (e as Error).message; }
  }
  let selected = $state<number | null>(null);
  // the token selected before this one: a monster's attacks aim at it by default (T6.26)
  let prevSel = $state<number | null>(null);
  let lastSel: number | null = null;
  $effect(() => { const now = selected; untrack(() => { if (lastSel !== null && lastSel !== now) prevSel = lastSel; lastSel = now; }); });
  // a save asked from a monster's action fills the group save form (T6.27)
  let savePrefill = $state<Record<string, any> | null>(null);
  // a monster's stat block over the map, and the token its attacks aim at (T6.26)
  let showBlock = $state(false);
  let mtarget = $state("");
  let mcover = $state<AttackCover | "">("");
  let penColor = $state("#d03030");
  let gmLayer = $state(false);
  let pings = $state<Point[]>([]);
  let art = $state<Record<string, string>>({});
  let initiative = $state<any>(null);
  let fog = $state<{ enabled: boolean; revealed: any } | null>(null);
  let fogBox = $state<{ x1: number; y1: number; x2: number; y2: number; hide: boolean } | null>(null);
  // Dynamic vision (T3.7): what a player sees now and has seen before, and the doors they know of
  let vision = $state<{ visible: any; explored: any } | null>(null);
  let doors = $state<any[]>([]);
  let viewAs = $state("");                   // a GM looking through a player's eyes: their user id
  let showWalls = $state(true);
  const asPlayer = $derived(!isGm || viewAs !== "");
  const segs = $derived<Seg[]>(scene?.walls?.segments ?? []);
  const lights = $derived<Light[]>(scene?.walls?.lights ?? []);
  const shownDoors = $derived(asPlayer ? doors : segs.filter((w) => w.kind === "door"));
  // the wall editor (T3.8)
  let wallKind = $state<"wall" | "door" | "window" | "light">("wall");
  let chain = $state<number[] | null>(null);
  let cursor = $state<{ x: number; y: number } | null>(null);
  let selSeg = $state<number | null>(null);
  let selLight = $state<number | null>(null);
  let lightFt = $state(30);
  let dragEnd = $state<{ id: number; end: "a" | "b"; x: number; y: number } | null>(null);
  const seg = $derived(segs.find((w) => w.id === selSeg) ?? null);
  // editor state belongs to one scene, as the GM sees it (reviews U2, U4): a scene change or "view as" drops it
  const editKey = $derived(`${scene?.id ?? ""}:${viewAs}`);
  $effect(() => {
    editKey;
    untrack(() => {
      chain = null; dragEnd = null; selSeg = null; selLight = null; fogBox = null; tplDraft = null;
      if (viewAs && (tool === "walls" || tool === "fog")) tool = "move";
    });
  });
  const lamp = $derived(lights.find((l) => l.id === selLight) ?? null);
  async function wallEdit(...edits: object[]): Promise<boolean> {
    error = "";
    try { await api("POST", `/api/campaigns/${campaign}/scenes/${scene!.id}/walls`, { edits }); await load(); return true; }
    catch (e) { error = (e as Error).message; return false; }
  }
  async function useDoor(d: any) {
    error = "";
    try { await api("POST", `/api/campaigns/${campaign}/scenes/${scene!.id}/doors/${d.id}`, { closed: !d.closed }); await load(); }
    catch (e) { error = (e as Error).message; }
  }
  async function sceneSet(body: object) {
    error = "";
    try { await api("PATCH", `/api/campaigns/${campaign}/scenes/${scene!.id}`, body); await load(); }
    catch (e) { error = (e as Error).message; }
  }
  async function forgetExplored() {
    if (!await ask({ title: "Forget what's been explored?", body: "Every player's explored areas on this scene go dark again.",
                     ok: "Forget explored", danger: true })) return;
    try { await api("DELETE", `/api/campaigns/${campaign}/scenes/${scene!.id}/explored`); } catch (e) { error = (e as Error).message; }
  }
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
  // a player's map that is all fog, or all out of sight, says so rather than showing a black box
  const unrevealed = $derived(!asPlayer || !scene ? ""
    : fog?.enabled && !fogPath(fog.revealed, 1) ? "The DM hasn't revealed any of this map yet."
    : vision && !fogPath(vision.visible, 1) && !fogPath(vision.explored, 1) ? "Your character can't see anything here yet." : "");
  // the server's health word for players, worked out the same way from HP for the GM (table/tokens.py)
  const healthOf = (t: any): string | null => {
    if (t.health) return t.health;
    if (t.hp === undefined || t.hp === null || !t.hp_max) return null;
    return t.hp <= 0 ? "down" : t.hp * 2 <= t.hp_max ? "bloodied" : t.hp < t.hp_max ? "hurt" : "unhurt";
  };
  // a token's tooltip (T6.39): its name, its state, its conditions in full, and HP for those who get numbers
  function tokenTip(t: any, hw: string | null): string {
    const parts = [`${t.name}${t.fallen ? ` (${t.fallen})` : hw ? ` (${hw})` : ""}${t.hidden ? ", hidden" : ""}`];
    if (t.hp !== undefined && t.hp !== null && t.hp_max) parts.push(`${t.hp}/${t.hp_max} HP${t.temp_hp ? ` +${t.temp_hp} temporary` : ""}`);
    if ((t.conditions ?? []).length) parts.push(t.conditions.join(", "));
    return parts.join(" · ");
  }
  // the page's turn banner (T6.11): whose turn it is, when the token is one of this user's PCs
  $effect(() => {
    const cur = initiative?.active ? initiative.entries.find((e: any) => e.id === initiative.current) : null;
    const next = cur && mineToken(cur.token) ? { entry: cur.id, name: String(cur.name) } : null;
    const was = untrack(() => myTurn);
    if (next?.entry !== was?.entry || next?.name !== was?.name) myTurn = next;
  });

  let active = $state<number | null>(null);
  let overrides = $state<Record<string, number>>({});
  let preview = $state<number | null>(null);
  let scenes = $state<Scene[]>([]);
  let library = $state<{ path: string; imported: boolean }[]>([]);
  let image = $state("");
  let error = $state("");
  let gridPx = $state(70);
  let forUser = $state("");
  // the DM's rail folds away to give the map the room (T6.10); below 1100 px it's a drawer, shut at first (T6.14)
  const narrow = () => typeof matchMedia === "function" && matchMedia("(max-width: 1100px)").matches;
  let railFolded = $state(narrow());
  // crossing 1100 px (a tablet turned, a window resized) folds or opens the rail again (review P8)
  $effect(() => {
    if (typeof matchMedia !== "function") return;
    const mq = matchMedia("(max-width: 1100px)");
    const on = (e: MediaQueryListEvent) => { railFolded = e.matches; };
    mq.addEventListener("change", on);
    return () => mq.removeEventListener("change", on);
  });
  // Escape shuts the rail when it's a drawer over the map, unless a dialog takes the key first (review P8, P9)
  function railKey(ev: KeyboardEvent) {
    if (ev.key !== "Escape" || railFolded || !narrow() || ev.defaultPrevented || document.querySelector("dialog[open]")) return;
    railFolded = true;
    document.querySelector<HTMLElement>('[data-testid="rail-fold"]')?.focus();
  }

  // the view box, in map pixels
  let vx = $state(0), vy = $state(0), vw = $state(1), vh = $state(1);
  let svg: SVGSVGElement | undefined = $state();

  const players = $derived(members.filter((m) => m.role === "player" || m.role === "spectator"));
  const spectator = $derived(members.find((m) => m.user_id === me)?.role === "spectator");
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
        const q = new URLSearchParams();
        if (isGm && preview !== null) q.set("scene", String(preview));
        if (isGm && viewAs) q.set("as", viewAs);
        const qs = q.toString();
        t = await api("GET", `/api/campaigns/${campaign}/table${qs ? `?${qs}` : ""}`);
      } catch (e) {
        if (isGm && viewAs && (e as ApiError).status === 404) { viewAs = ""; return; }   // they left (U10)
        if (isGm && preview !== null && (e as ApiError).status === 404) { preview = null; return; }   // S7
        throw e;
      }
      if (mine !== loadSeq) return;
      const fresh = !scene || !t.scene || scene.id !== t.scene.id || scene.asset !== t.scene.asset;
      if (fresh) image = "";
      scene = t.scene;
      if (isGm && !t.as) { active = t.active; overrides = t.overrides; }   // a player's table has neither (U1)
      // a reload mid-drag still applies; the dragged token keeps following the pointer, and a drag of a
      // token that has gone (removed, hidden) stops (review K6)
      tokens = t.tokens;
      settleClaims();
      if (dragTok && !tokens.some((x) => x.id === dragTok!.id)) dragTok = null;
      if (selected !== null && !tokens.some((x) => x.id === selected)) selected = null;
      drawings = t.drawings; templates = t.templates ?? []; saves = t.saves ?? []; diagonals = t.diagonals; initiative = t.initiative; fog = t.fog ?? null;
      vision = t.vision ?? null; doors = t.doors ?? [];
      if (selSeg !== null && !(t.scene?.walls?.segments ?? []).some((w: Seg) => w.id === selSeg)) selSeg = null;
      if (selLight !== null && !(t.scene?.walls?.lights ?? []).some((l: Light) => l.id === selLight)) selLight = null;
      for (const tk of t.tokens) if (tk.art && !art[tk.art])
        assetUrl(campaign, tk.art).then((u) => (art = { ...art, [tk.art]: u })).catch(() => {});
      if (scene && fresh) fit();
      if (scene) {
        const url = await assetUrl(campaign, scene.asset);
        if (mine === loadSeq) image = url;
      }
      if (isGm) {
        const [sc, lib, ch, en] = await Promise.all([api("GET", `/api/campaigns/${campaign}/scenes`),
                                                     api("GET", `/api/campaigns/${campaign}/map-library`),
                                                     api("GET", `/api/campaigns/${campaign}/characters`),
                                                     api("GET", `/api/campaigns/${campaign}/encounters`).catch(() => [])]);
        if (mine === loadSeq) { scenes = sc; library = lib; chars = ch; encounters = en.filter((x: any) => !x.error); }
      }
    } catch (e) { if (mine === loadSeq) error = (e as Error).message; }
  }
  let timer: ReturnType<typeof setTimeout> | null = null;
  $effect(() => {
    changes; preview; viewAs; mapChanges;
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
    vx = -(scene.offset_x ?? 0); vy = -(scene.offset_y ?? 0); vw = scene.width; vh = scene.height;
  }

  // a map from the GM's computer (T6.37): checked here first, then by the server, which has the last word
  let mapFile = $state<File | null>(null);
  let mapName = $state("");
  let uploading = $state(false);
  let mapInput: HTMLInputElement | undefined = $state();
  const mapFileProblem = $derived(mapFile ? mapProblem(mapFile) : "");
  async function uploadMap() {
    if (!mapFile || mapFileProblem) return;
    error = ""; uploading = true;
    const q = new URLSearchParams();
    if (mapName.trim()) q.set("name", mapName.trim());
    else q.set("name", mapFile.name.replace(/\.[^.]+$/, "").replace(/[_-]+/g, " ").slice(0, 80));
    if (isPicture(mapFile)) q.set("grid", String(gridPx));
    try {
      const sc = await upload(`/api/campaigns/${campaign}/scenes/upload?${q}`, mapFile);
      mapFile = null; mapName = "";
      if (mapInput) mapInput.value = "";
      preview = sc.id;
      await load();
    } catch (e) { error = (e as Error).message; }
    finally { uploading = false; }
  }

  // lining the grid up with the picture (T6.38): a draft previewed on the map until it's saved
  let gridDraft = $state<{ grid: number; ox: number; oy: number } | null>(null);
  $effect(() => { scene?.id; untrack(() => { gridDraft = null; }); });
  function startGrid() {
    if (scene) gridDraft = { grid: scene.grid, ox: scene.offset_x ?? 0, oy: scene.offset_y ?? 0 };
  }
  const gridProblem = $derived(!gridDraft ? "" : !(gridDraft.grid >= 8 && gridDraft.grid <= 1024) ? "a square is 8 to 1024 px"
    : !(gridDraft.ox >= 0 && gridDraft.ox < gridDraft.grid && gridDraft.oy >= 0 && gridDraft.oy < gridDraft.grid)
      ? "an offset is from 0 up to one square" : "");
  // tokens keep their squares, so a bigger square can leave some off the map; the server moves them onto its
  // nearest squares on save (review G4), and the panel says how many before then
  const offMap = $derived.by(() => {
    if (!gridDraft || !scene || gridProblem) return 0;
    const cols = (scene.width - gridDraft.ox) / gridDraft.grid, rows = (scene.height - gridDraft.oy) / gridDraft.grid;
    return tokens.filter((t) => t.x > Math.max(0, cols - (t.size ?? 1)) + 1e-6 || t.y > Math.max(0, rows - (t.size ?? 1)) + 1e-6).length;
  });
  function nudge(k: "grid" | "ox" | "oy", by: number) {
    if (!gridDraft) return;
    const v = Math.round((gridDraft[k] + by) * 100) / 100;
    gridDraft = { ...gridDraft, [k]: k === "grid" ? v : ((v % gridDraft.grid) + gridDraft.grid) % gridDraft.grid };
  }
  async function saveGrid() {
    if (!gridDraft || gridProblem) return;
    const d = gridDraft;
    await sceneSet({ grid: d.grid, offset_x: d.ox, offset_y: d.oy });
    if (!error) { gridDraft = null; fit(); }
  }
  // where the picture sits on the map, in map pixels: moved by the offset, and during a preview scaled so the
  // drafted squares fall on the current ones
  const pic = $derived.by(() => {
    if (!scene) return { x: 0, y: 0, w: 1, h: 1 };
    const d = gridDraft, k = d ? scene.grid / d.grid : 1;
    const ox = d ? d.ox : scene.offset_x ?? 0, oy = d ? d.oy : scene.offset_y ?? 0;
    return { x: -ox * k, y: -oy * k, w: scene.width * k, h: scene.height * k };
  });
  const gridShown = $derived(!!gridDraft || scene?.show_grid !== false);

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

  // a download needs the login token, so it's fetched and saved from an object URL (T5.4)
  async function exportScene(id: number, name: string) {
    error = "";
    try {
      const res = await fetch(`/api/campaigns/${campaign}/scenes/${id}/export.dd2vtt`,
                              { headers: { Authorization: `Bearer ${token() ?? ""}` } });
      if (!res.ok) throw new Error(`export failed (${res.status})`);
      const url = URL.createObjectURL(await res.blob());
      const a = document.createElement("a");
      a.href = url; a.download = `${name.replace(/[^A-Za-z0-9 _-]/g, "_") || "scene"}.dd2vtt`;
      document.body.appendChild(a); a.click(); a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 10000);
    } catch (e) { error = (e as Error).message; }
  }

  async function remove(id: number) {
    const name = scenes.find((s) => s.id === id)?.name ?? "this scene";
    if (!await ask({ title: `Delete ${name}?`, body: "Its tokens, drawings, fog and walls go with it. The map file stays in the library.",
                     ok: "Delete scene", danger: true })) return;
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
  // the PC tokens this player controls, so the log can offer to apply damage cards aimed at them (T3.11)
  $effect(() => {
    const ids = tokens.filter((t) => t.kind === "pc" && (t.controllers ?? []).includes(me)).map((t) => t.id);
    untrack(() => { if (ids.join() !== ownPcs.join()) ownPcs = ids; });
  });

  // two fingers zoom and pan the map (T7.15). The second finger drops whatever the first had begun, and what's
  // left of the gesture does nothing until every finger is up.
  const fingers = new Map<number, { clientX: number; clientY: number }>();
  let pinch: { d: number; x: number; y: number } | null = null;
  let pinched = false;
  let tap: (() => void) | null = null;          // a ping or a spawn by touch waits for the finger to lift
  function spread() {
    const [a, b] = [...fingers.values()];
    return { d: Math.max(1, Math.hypot(a.clientX - b.clientX, a.clientY - b.clientY)),
             x: (a.clientX + b.clientX) / 2, y: (a.clientY + b.clientY) / 2 };
  }
  function finger(ev: PointerEvent): boolean {
    if (ev.pointerType !== "touch") return false;
    if (!fingers.size) pinched = false;
    fingers.set(ev.pointerId, { clientX: ev.clientX, clientY: ev.clientY });
    if (fingers.size < 2) return false;
    drag = null; dragTok = null; ruler = null; pen = null; fogBox = null; tplDraft = null; dragEnd = null; tap = null;
    pinch = fingers.size === 2 ? spread() : null;
    pinched = true;
    return true;
  }
  function pinchMove(ev: PointerEvent): boolean {
    if (!fingers.has(ev.pointerId)) return false;
    fingers.set(ev.pointerId, { clientX: ev.clientX, clientY: ev.clientY });
    if (!pinched) return false;
    if (pinch && fingers.size === 2) {
      const now = spread(), was = toMap({ clientX: pinch.x, clientY: pinch.y });
      zoomAt(was.x, was.y, pinch.d / now.d);
      const at = toMap({ clientX: now.x, clientY: now.y });
      vx += was.x - at.x; vy += was.y - at.y;               // the point under the fingers stays under them
      pinch = now;
    }
    return true;
  }
  function lift(ev: PointerEvent): boolean {
    if (!fingers.delete(ev.pointerId)) return false;
    pinch = null;
    const act = tap; tap = null;
    if (pinched) return true;
    if (act && ev.type === "pointerup") act();
    return false;
  }

  // the focused token moves with the arrow keys (T7.15), through the same request as a drag. Presses close
  // together are one move, so five squares is one line in the log and one check by the server.
  let keyed = $state<{ id: number; x: number; y: number } | null>(null);
  let keyTimer: ReturnType<typeof setTimeout> | undefined;
  const STEP: Record<string, [number, number]> = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] };
  async function settleKeys() {
    clearTimeout(keyTimer);
    const k = keyed;
    if (!k) return;
    const was = tokens.find((t) => t.id === k.id);
    if (was && (was.x !== k.x || was.y !== k.y)) {
      tokens = tokens.map((t) => (t.id === k.id ? { ...t, x: k.x, y: k.y } : t));
      keyed = null;
      try { await api("PATCH", `/api/campaigns/${campaign}/tokens/${k.id}`, { x: k.x, y: k.y }); }
      catch (e) { error = (e as Error).message; load(); }
    } else keyed = null;
  }
  $effect(() => () => clearTimeout(keyTimer));
  function tokenKey(ev: KeyboardEvent, t: any) {
    if (ev.ctrlKey || ev.metaKey || ev.altKey) return;
    if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); selected = t.id; return; }
    const step = STEP[ev.key];
    if (!step || !scene || !canMove(t) || dragTok) return;
    ev.preventDefault();
    if (keyed && keyed.id !== t.id) settleKeys();
    const from = keyed ?? t, by = t.size < 1 ? 0.5 : 1;
    const to = snap(from.x + step[0] * by + t.size / 2, from.y + step[1] * by + t.size / 2, t.size, false, scene.cols, scene.rows);
    keyed = { id: t.id, x: to.x, y: to.y };
    clearTimeout(keyTimer);
    keyTimer = setTimeout(settleKeys, 350);
  }
  // N is Next turn for the GM, unless someone is typing or a dialog is open
  function nextKey(ev: KeyboardEvent) {
    if (ev.key.toLowerCase() !== "n" || ev.repeat || ev.ctrlKey || ev.metaKey || ev.altKey || !isGm || viewAs) return;
    const t = ev.target as HTMLElement | null;
    if ((t && (/^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName) || t.isContentEditable)) || document.querySelector("dialog[open]")) return;
    if (!initiative?.current || !svg?.getClientRects().length) return;            // no fight, or another tab is showing
    ev.preventDefault();
    api("POST", `/api/campaigns/${campaign}/initiative/next`, { from: initiative.current }).then(load)
      .catch((e) => { error = (e as Error).message; });
  }

  function down(ev: PointerEvent) {
    if (!scene || ev.button !== 0) return;
    if (finger(ev)) return;
    if (keyed) settleKeys();
    const at = sq(ev);
    (ev.currentTarget as Element).setPointerCapture(ev.pointerId);
    if (tool === "ruler") { ruler = { x1: at.x, y1: at.y, x2: at.x, y2: at.y }; return; }
    if (tool === "draw") { pen = [[Math.min(scene.cols, Math.max(0, at.x)), Math.min(scene.rows, Math.max(0, at.y))]]; return; }
    if (tool === "fog" && isGm && !viewAs) { fogBox = { x1: at.x, y1: at.y, x2: at.x, y2: at.y, hide: ev.shiftKey }; return; }
    if (tool === "template") {
      // on the map, and a size even when the field was cleared (review C13)
      tplDraft = { shape: tplShape, origin: [Math.min(scene.cols, Math.max(0, snapHalf(at.x, ev.altKey))),
                                             Math.min(scene.rows, Math.max(0, snapHalf(at.y, ev.altKey)))],
                   size: Math.max(5, Number(tplSize) || 5), angle: 0, width: Math.max(5, Number(tplWidth) || 5) };
      return;
    }
    if (tool === "ping" || (tool === "spawn" && isGm)) {
      const on = scene.id, act = tool === "ping"
        ? () => { send({ type: "point", scene: on, x: at.x, y: at.y }).catch(() => {}); }
        : () => { spawnAt(Math.min(scene!.cols, Math.max(0, at.x)), Math.min(scene!.rows, Math.max(0, at.y))); };
      if (ev.pointerType === "touch") tap = act; else act();
      return;
    }
    if (tool === "walls" && isGm && !viewAs) {
      // a finger waits for the lift like a ping, unless it's on the selected wall's end, which it drags
      const free = ev.altKey, onEnd = seg && [seg.a, seg.b].some((e) => Math.hypot(e[0] - at.x, e[1] - at.y) < 0.3);
      if (ev.pointerType === "touch" && !onEnd) tap = () => wallDown(at, free); else wallDown(at, free);
      return;
    }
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
  // Click to start a line of walls and click again for each corner; click the last point again (a
  // double-click) or press Escape to stop. Click a wall to select it, then drag its ends.
  function wallDown(at: { x: number; y: number }, free: boolean) {
    const p = onMap(at, free);
    if (wallKind === "light") {
      const hit = nearestLight(lights, at);
      if (hit) { selLight = hit.id; selSeg = null; return; }
      selLight = null;
      wallEdit({ op: "add_light", x: p[0], y: p[1], dim: lightFt });
      return;
    }
    if (chain) {
      if (chain[0] === p[0] && chain[1] === p[1]) { chain = null; return; }
      const a = chain;
      chain = p;
      wallEdit({ op: "add", kind: wallKind, a, b: p }).then((ok) => { if (!ok && chain === p) chain = a; });   // U9
      return;
    }
    if (seg) {
      for (const end of ["a", "b"] as const)
        if (Math.hypot(seg[end][0] - at.x, seg[end][1] - at.y) < 0.3) { dragEnd = { id: seg.id, end, x: p[0], y: p[1] }; return; }
    }
    // a click near a wall's middle picks it; one at a wall's end starts a new line there, since walls join end to end
    const hit = nearestSeg(segs, at);
    const atEnd = hit && [hit.a, hit.b].some((e) => Math.hypot(e[0] - at.x, e[1] - at.y) < 0.3);
    if (hit && !atEnd) { selSeg = hit.id; selLight = null; return; }
    selSeg = null; selLight = null;
    chain = p;
  }
  function onMap(at: { x: number; y: number }, free: boolean) {
    return [Math.min(scene!.cols, Math.max(0, snapHalf(at.x, free))), Math.min(scene!.rows, Math.max(0, snapHalf(at.y, free)))];
  }
  function keydown(ev: KeyboardEvent) {
    // Escape in a text field belongs to the field (review U9)
    const t = ev.target as HTMLElement | null;
    if (ev.key !== "Escape" || tool !== "walls" || (t && /^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName))) return;
    chain = null; dragEnd = null; selSeg = null; selLight = null;
  }

  function move(ev: PointerEvent) {
    if (pinchMove(ev)) return;
    if (tool === "walls" && scene) {
      const at = sq(ev);
      const p = onMap(at, ev.altKey);
      cursor = { x: p[0], y: p[1] };
      if (dragEnd) dragEnd = { ...dragEnd, x: cursor.x, y: cursor.y };
      return;
    }
    if (ruler) { const at = sq(ev); ruler = { ...ruler, x2: at.x, y2: at.y }; return; }
    if (fogBox) { const at = sq(ev); fogBox = { ...fogBox, x2: at.x, y2: at.y }; return; }
    if (tplDraft) { tplDraft = { ...tplDraft, angle: aim(tplDraft.origin, sq(ev), ev.altKey) }; return; }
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
    if (lift(ev)) return;
    drag = null;
    ruler = null;
    if (dragEnd) {
      const d = dragEnd; dragEnd = null;
      const was = segs.find((w) => w.id === d.id)?.[d.end];
      if (!was || was[0] !== d.x || was[1] !== d.y) await wallEdit({ op: "move", id: d.id, [d.end]: [d.x, d.y] });   // U9
      return;
    }
    if (fogBox) {
      const b = fogBox; fogBox = null;
      // whole squares, so revealed areas line up with the grid
      const r = [Math.floor(Math.min(b.x1, b.x2)), Math.floor(Math.min(b.y1, b.y2)),
                 Math.ceil(Math.max(b.x1, b.x2)), Math.ceil(Math.max(b.y1, b.y2))];
      if (r[2] > r[0] && r[3] > r[1]) await setFog(b.hide ? { hide: r } : { reveal: r });
      return;
    }
    if (tplDraft) {
      const t = tplDraft; tplDraft = null;
      try { await api("POST", `/api/campaigns/${campaign}/scenes/${scene!.id}/templates`,
                      { shape: t.shape, origin: t.origin, size: t.size, angle: t.angle, width: t.width }); await load(); }
      catch (e) { error = (e as Error).message; }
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
    if (await ask({ title: "Clear every drawing?", body: "Everyone's drawings on this scene are removed, the GM layer's too.",
                    ok: "Clear all", danger: true })) await api("DELETE", `/api/campaigns/${campaign}/scenes/${scene!.id}/drawings`);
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

  // --- spawning a saved encounter (T6.31): pick it, then click the map where the monsters appear ----------
  let encounters = $state<{ slug: string; name: string }[]>([]);
  let spawnEnc = $state("");
  let spawnHp = $state<"average" | "rolled">("average");
  let spawnInit = $state(true);
  let spawnGroup = $state(true);
  let spawned = $state<{ id: number; name: string; hp: number; roll?: string }[]>([]);
  function placeSpawn() {
    spawned = [];
    tool = "spawn";
    if (narrow()) railFolded = true;            // on a phone the drawer covers the map
  }
  async function spawnAt(x: number, y: number) {
    tool = "move";
    error = "";
    try {
      const r: any = await api("POST", `/api/campaigns/${campaign}/scenes/${scene!.id}/spawn`,
                               { encounter: spawnEnc, x, y, hp: spawnHp, initiative: spawnInit, group: spawnInit && spawnGroup,
                                 hidden: addHidden });
      spawned = r.tokens;
      await load();
    } catch (e) { error = (e as Error).message; }
  }
</script>

<svelte:window onkeydown={(e) => { keydown(e); railKey(e); nextKey(e); }} />
<div class="tablegrid" class:gm-grid={isGm} class:folded={railFolded}>
  {#if isGm}
    <aside class="leftrail" aria-label="The DM's tools">
      <button class="quiet small fold" onclick={() => (railFolded = !railFolded)} aria-expanded={!railFolded}
              aria-controls={`dm-rail-${campaign}`} title={railFolded ? "Show the DM's tools" : "Fold the DM's tools away"}
              data-testid="rail-fold"><span class="wide">{railFolded ? "»" : "« Fold"}</span><span class="narrow">DM tools</span></button>
    {#if !railFolded}<div class="scrim" aria-hidden="true" onclick={() => (railFolded = true)}></div>{/if}
    <div class="panel gm stack" id={`dm-rail-${campaign}`} class:hidden={railFolded} data-testid="scene-panel">
        <div class="row drawer-head"><b class="serif">DM tools</b><span class="grow"></span>
          <button class="quiet small" onclick={() => (railFolded = true)} data-testid="rail-close">Close</button></div>
        <p class="muted small-text">Everyone sees: <b data-testid="active-scene">{sceneName(active)}</b>
          {#if preview !== null}· you're previewing <b>{sceneName(preview)}</b>{/if}</p>
        {#each Object.entries(overrides) as [uid, sid]}
          <p class="muted small-text">{members.find((m) => String(m.user_id) === uid)?.username ?? uid} sees {sceneName(sid)}
            <button class="ghost small" onclick={() => activate(null, Number(uid))}>back to the table</button></p>
        {/each}
        {#if scene}
          <h4>This scene</h4>
        <div class="row small-text vis" data-testid="vision-settings">
          <label>light <select value={scene.light ?? "bright"} onchange={(e) => sceneSet({ light: (e.target as HTMLSelectElement).value })}
                               disabled={viewAs !== ""} data-testid="scene-light">
            <option value="bright">bright</option><option value="dim">dim</option><option value="dark">dark</option></select></label>
          <label>vision <select value={scene.vision ?? "manual"} onchange={(e) => sceneSet({ vision: (e.target as HTMLSelectElement).value })}
                                disabled={viewAs !== ""} data-testid="scene-vision">
            <option value="manual">manual fog</option><option value="dynamic">dynamic</option></select></label>
          <label>view as <select bind:value={viewAs} data-testid="view-as">
            <option value="">the GM</option>{#each players as p}<option value={String(p.user_id)}>{p.username}</option>{/each}</select></label>
          {#if !viewAs}<label><input type="checkbox" bind:checked={showWalls} /> walls</label>{/if}
          {#if scene.vision === "dynamic" && !viewAs}<button class="ghost small" onclick={forgetExplored}>Forget explored</button>{/if}
          {#if viewAs}<b class="feet" data-testid="viewing-as">Viewing as {players.find((p) => String(p.user_id) === viewAs)?.username}</b>{/if}
        </div>
        {#if !viewAs}
          <div class="gridbox stack small-text" data-testid="grid-panel">
            <div class="row">
              <label class="row"><input type="checkbox" checked={scene.show_grid !== false}
                     onchange={(e) => sceneSet({ show_grid: (e.target as HTMLInputElement).checked })} data-testid="grid-show" /> grid lines</label>
              <span class="grow"></span>
              {#if !gridDraft}<button class="small" onclick={startGrid} data-testid="grid-align">Line up the grid…</button>{/if}
            </div>
            {#if gridDraft}
              <p class="muted">Move the yellow lines onto the picture's own grid. Walls, lights and drawings stay on the picture; tokens keep their squares unless the new map is too small for them.</p>
              {#each [["grid", "Square", "px", 0.25], ["ox", "Offset across", "px", 1], ["oy", "Offset down", "px", 1]] as [k, l, u, step] (k)}
                <div class="row nudge">
                  <label class="row grow" for={`grid-${k}`}>{l}</label>
                  <button class="small quiet" onclick={() => nudge(k as any, -(step as number))} aria-label={`${l} smaller`}>−</button>
                  <input id={`grid-${k}`} type="number" min="0" max="1024" step={step} value={gridDraft[k as "grid"]}
                         oninput={(e) => { const v = Number((e.target as HTMLInputElement).value); if (Number.isFinite(v)) gridDraft = { ...gridDraft!, [k as string]: v }; }}
                         data-testid={`grid-${k}`} />
                  <button class="small quiet" onclick={() => nudge(k as any, step as number)} aria-label={`${l} larger`}>+</button>
                  <span class="muted">{u}</span>
                </div>
              {/each}
              {#if gridProblem}<p class="error" role="alert" data-testid="grid-problem">{gridProblem}</p>{/if}
              {#if offMap}<p class="muted" role="status" data-testid="grid-offmap">{offMap} token{offMap === 1 ? "" : "s"} would be off this map; saving moves {offMap === 1 ? "it" : "them"} onto the nearest squares.</p>{/if}
              <div class="row">
                <button class="primary small" disabled={!!gridProblem} onclick={saveGrid} data-testid="grid-save">Save the grid</button>
                <button class="quiet small" onclick={() => (gridDraft = null)} data-testid="grid-cancel">Cancel</button>
              </div>
            {/if}
          </div>
        {/if}
        {/if}
        <h4>Scenes</h4>
        {#each scenes as s (s.id)}
          <div class="row scene" data-testid="scene-row">
            <button class="ghost name" onclick={() => (preview = s.id)}>{s.name}</button>
            {#if s.id === active}<span class="tag">shown</span>
            {:else}<button class="small" onclick={() => activate(s.id)} data-testid="scene-activate">Show to all</button>{/if}
            <button class="ghost small" onclick={() => exportScene(s.id, s.name)} title="Download as Universal VTT (.dd2vtt)"
                    data-testid="scene-export">Export</button>
            <button class="ghost small" onclick={() => remove(s.id)} title="Delete">✕</button>
          </div>
        {/each}
        {#if scenes.length && players.length}
          <div class="row">
            <select bind:value={forUser} aria-label="Show the previewed scene to a player" data-testid="scene-user">
              <option value="">Show the previewed scene to…</option>
              {#each players as p}<option value={String(p.user_id)}>{p.username}</option>{/each}
            </select>
            <button class="small" disabled={!forUser || !scene} onclick={() => activate(scene!.id, Number(forUser))}>Show</button>
          </div>
        {/if}
        <h4>Map library</h4>
        <label class="row small-text">Grid for images <input type="number" min="8" max="1024" bind:value={gridPx} data-testid="grid-px" /> px</label>
        <div class="upload stack small-text" data-testid="map-upload">
          <div class="row">
            <label class="filebtn">Upload a map…
              <input class="visually-hidden" type="file" accept=".png,.jpg,.jpeg,.webp,.dd2vtt,.uvtt" bind:this={mapInput}
                     onchange={(e) => { mapFile = (e.target as HTMLInputElement).files?.[0] ?? null; mapName = ""; }} data-testid="map-file" /></label>
            {#if mapFile}<span class="fname" title={mapFile.name}>{mapFile.name}</span>{/if}
          </div>
          {#if !mapFile}<span class="muted">PNG, JPEG or WebP up to 20 MB; .dd2vtt or .uvtt up to 60 MB.</span>{/if}
          {#if mapFile}
            <input placeholder="Scene name" aria-label="Scene name" bind:value={mapName} data-testid="map-name" />
            {#if mapFileProblem}<p class="error" data-testid="map-file-problem">{mapFileProblem}</p>
            {:else}<p class="muted">{isPicture(mapFile) ? `A picture: its squares are ${gridPx} px, as set above. You can line the grid up after.` : "A Universal VTT file brings its own grid and walls."}</p>{/if}
            <button class="small" disabled={!!mapFileProblem || uploading} onclick={uploadMap} data-testid="map-upload-send">{uploading ? "Uploading…" : "Upload"}</button>
          {/if}
        </div>
        <MapLibrary {campaign} changes={mapChanges} {library} onimport={importMap} />
        {#if scene}
          <h4>Add tokens</h4>
          <label class="row small-text"><input type="checkbox" bind:checked={addHidden} data-testid="add-hidden" /> add hidden</label>
          {#each chars as c (c.id)}
            <button class="small ghost pick" onclick={() => addToken({ kind: "pc", character: c.id })} data-testid="add-pc">+ {c.name}</button>
          {/each}
          <input placeholder="Monster, e.g. goblin" aria-label="Find a monster to add" bind:value={mq} oninput={searchMonsters} data-testid="add-monster-q" />
          {#each mhits as h (h.slug)}
            <button class="small ghost pick" onclick={() => addToken({ kind: "monster", monster: h.slug })} data-testid="add-monster">+ {h.name}</button>
          {/each}
          <div class="row"><input placeholder="Marker name" aria-label="Marker name" bind:value={markerName} />
            <button class="small" disabled={!markerName.trim()} onclick={() => addToken({ kind: "marker", name: markerName })}
                    aria-label="Add the marker">+</button></div>
          <h4>Spawn an encounter</h4>
          {#if encounters.length}
            <div class="stack small-text" data-testid="spawn-form">
              <select bind:value={spawnEnc} aria-label="Saved encounter" data-testid="spawn-enc"><option value="">encounter…</option>
                {#each encounters as e (e.slug)}<option value={e.slug}>{e.name}</option>{/each}</select>
              <label class="row">hit points <select bind:value={spawnHp} data-testid="spawn-hp">
                <option value="average">average</option><option value="rolled">rolled</option></select></label>
              <label class="row"><input type="checkbox" bind:checked={spawnInit} data-testid="spawn-init" /> add to initiative</label>
              {#if spawnInit}<label class="row"><input type="checkbox" bind:checked={spawnGroup} data-testid="spawn-group" /> one roll per kind</label>{/if}
              <button class="small" disabled={!spawnEnc} onclick={placeSpawn} data-testid="spawn-place">Place on the map…</button>
            </div>
          {:else}<p class="muted small-text">Saved encounters (the Fights tab) can be spawned here.</p>{/if}
          {#if spawned.length}
            <ul class="spawned small-text" data-testid="spawn-result">
              {#each spawned as t (t.id)}<li>{t.name}: HP {t.hp}{#if t.roll} <span class="muted">({t.roll})</span>{/if}</li>{/each}
            </ul>
          {/if}
        {/if}
    </div>
    </aside>
  {/if}
  <section class="board" aria-label="Map">
    {#if scene}
      <div class="tools row" data-testid="map-tools">
        <span class="scene-title serif" data-testid="scene-name">{scene.name}</span>
        <span class="seg" role="group" aria-label="Zoom">
          <button class="small" onclick={() => zoom(0.8)} aria-label="Zoom in">+</button>
          <button class="small" onclick={() => zoom(1.25)} aria-label="Zoom out">−</button>
          <button class="small" onclick={fit}>Fit</button>
        </span>
        <span class="seg" role="group" aria-label="Map tool">
        {#each [["move", "Move"], ["ruler", "Ruler"], ["draw", "Draw"], ["ping", "Ping"], ...(spectator ? [] : [["template", "Template"]]), ...(isGm && !viewAs ? [["fog", "Fog"], ["walls", "Walls"]] : [])] as [k, l]}
          <button class="small toggle" aria-pressed={tool === k} onclick={() => (tool = k as any)} data-testid={`tool-${k}`}>{l}</button>
        {/each}
        </span>
        {#if tool === "draw"}
          <input type="color" bind:value={penColor} title="Pen colour" aria-label="Pen colour" />
          {#if isGm}<label class="row small-text"><input type="checkbox" bind:checked={gmLayer} /> GM layer</label>{/if}
          <button class="ghost small" onclick={eraseMine}>Undo my last</button>
          {#if isGm}<button class="ghost small" onclick={clearAll}>Clear all</button>{/if}
        {/if}
        {#if tool === "template"}
          <select bind:value={tplShape} aria-label="Template shape" data-testid="tpl-shape">
            {#each ["sphere", "cone", "cube", "line"] as k}<option value={k}>{k}</option>{/each}</select>
          <label class="row small-text">{tplShape === "sphere" ? "radius" : tplShape === "cube" ? "side" : "length"}
            <input type="number" min="5" max="1000" step="5" bind:value={tplSize} data-testid="tpl-size" /> ft</label>
          {#if tplShape === "line"}<label class="row small-text">width
            <input type="number" min="5" max="60" step="5" bind:value={tplWidth} /> ft</label>{/if}
          <span class="muted small-text">press at the origin, drag to aim</span>
        {/if}
        {#if tool === "fog" && isGm}
          <label class="row small-text"><input type="checkbox" checked={fog?.enabled ?? false}
                 onchange={(e) => setFog({ enabled: (e.target as HTMLInputElement).checked })} data-testid="fog-on" /> fog on</label>
          <button class="ghost small" onclick={() => setFog({ all: "reveal" })}>Reveal all</button>
          <button class="ghost small" onclick={() => setFog({ all: "hide" })}>Hide all</button>
          <span class="muted small-text">drag to reveal, Shift-drag to hide</span>
        {/if}
        {#if tool === "walls" && isGm}
          {#each ["wall", "door", "window", "light"] as k}
            <button class="small toggle" aria-pressed={wallKind === k} onclick={() => { wallKind = k as any; chain = null; }}
                    data-testid={`wall-kind-${k}`}>{k}</button>
          {/each}
          {#if wallKind === "light"}<label class="row small-text">radius <input type="number" min="5" max="300" step="5" bind:value={lightFt} /> ft</label>{/if}
          <span class="muted small-text">{wallKind === "light" ? "click to place, click a light to pick it" : "click corners, click the last one again to stop; click a wall to pick it"}</span>
        {/if}
        {#if tool === "spawn"}
          <span class="feet" data-testid="spawn-hint">Click where the monsters appear</span>
          <button class="ghost small" onclick={() => (tool = "move")}>Cancel</button>
        {/if}
        {#if ruler}<span class="feet" data-testid="ruler-feet">{feetBetween(ruler.x1, ruler.y1, ruler.x2, ruler.y2, diagonals)} ft</span>{/if}
        {#if dragTok}<span class="feet" data-testid="drag-feet">{dragFeet} ft</span>{/if}
        {#if viewAs}<b class="feet">Viewing as {players.find((p) => String(p.user_id) === viewAs)?.username}</b>{/if}
      </div>
      {#if isGm}
        {#if tool === "walls" && (seg || lamp) && !viewAs}
          <div class="tools row small-text" data-testid="wall-panel">
            {#if seg}
              <select value={seg.kind} aria-label="Kind of wall" onchange={(e) => wallEdit({ op: "set", id: seg!.id, kind: (e.target as HTMLSelectElement).value })} data-testid="seg-kind">
                <option value="wall">wall</option><option value="door">door</option><option value="window">window</option></select>
              {#if seg.kind === "door"}
                <label><input type="checkbox" checked={seg.closed} onchange={() => wallEdit({ op: "set", id: seg!.id, closed: !seg!.closed })} data-testid="seg-closed" /> closed</label>
                <label><input type="checkbox" checked={seg.locked} onchange={() => wallEdit({ op: "set", id: seg!.id, locked: !seg!.locked })} data-testid="seg-locked" /> locked</label>
                <label><input type="checkbox" checked={seg.secret} onchange={() => wallEdit({ op: "set", id: seg!.id, secret: !seg!.secret })} data-testid="seg-secret" /> secret</label>
              {/if}
              <button class="ghost small" onclick={() => { const id = seg!.id; selSeg = null; wallEdit({ op: "delete", id }); }} data-testid="seg-delete">Delete</button>
            {:else if lamp}
              <label>radius <input type="number" min="0" max="300" step="5" value={lamp.dim}
                                   onchange={(e) => wallEdit({ op: "set_light", id: lamp!.id, dim: Number((e.target as HTMLInputElement).value) })} /> ft</label>
              <button class="ghost small" onclick={() => { const id = lamp!.id; selLight = null; wallEdit({ op: "delete_light", id }); }} data-testid="light-delete">Delete</button>
            {/if}
          </div>
        {/if}
      {/if}
      <div class="mapwrap" style:--ar={`${scene.width} / ${scene.height}`}>
      <svg bind:this={svg} viewBox={`${vx} ${vy} ${vw} ${vh}`} data-testid="map" role="application"
           onwheel={wheel} onpointerdown={down} onpointermove={move} onpointerup={up} onpointercancel={(e) => { dragEnd = null; tplDraft = null; up(e); }}>
        <defs>
          <!-- a bloodied HP bar is hatched, not only red (T6.13) -->
          <pattern id={`hatch-${campaign}`} width={scene.grid * 0.12} height={scene.grid * 0.12} patternUnits="userSpaceOnUse"
                   patternTransform="rotate(45)">
            <rect width={scene.grid * 0.12} height={scene.grid * 0.12} fill="#d33" />
            <rect width={scene.grid * 0.05} height={scene.grid * 0.12} fill="#6a0d0d" />
          </pattern>
          <pattern id="grid-{campaign}" width={scene.grid} height={scene.grid} patternUnits="userSpaceOnUse">
            <!-- while the grid is being lined up its lines are bright and thicker, so they read over any picture -->
            <path d={`M ${scene.grid} 0 L 0 0 0 ${scene.grid}`} fill="none" stroke={gridDraft ? "#ffd84a" : "rgba(0,0,0,0.25)"}
                  stroke-width={gridDraft ? Math.max(1.5, scene.grid / 40) : 1} />
          </pattern>
        </defs>
        {#if image}<image href={image} x={pic.x} y={pic.y} width={pic.w} height={pic.h} preserveAspectRatio="none" data-testid="map-image" />{/if}
        {#if fog?.enabled}
          <mask id={`fogmask-${campaign}`}>
            <rect x={pic.x} y={pic.y} width={pic.w} height={pic.h} fill="white" />
            <path d={fogPath(fog.revealed, scene.grid)} fill="black" fill-rule="evenodd" />
          </mask>
          <rect x={pic.x} y={pic.y} width={pic.w} height={pic.h} fill="#0b0b10" opacity={asPlayer ? 1 : 0.5}
                mask={`url(#fogmask-${campaign})`} pointer-events="none" data-testid="fog" />
        {/if}
        {#if vision}
          <!-- explored but not in sight now: the map shows, dimmed, and the server sends no tokens there -->
          <mask id={`dimmask-${campaign}`}>
            <rect x={pic.x} y={pic.y} width={pic.w} height={pic.h} fill="black" />
            <path d={fogPath(vision.explored, scene.grid)} fill="white" fill-rule="evenodd" />
            <path d={fogPath(vision.visible, scene.grid)} fill="black" fill-rule="evenodd" />
          </mask>
          <rect x={pic.x} y={pic.y} width={pic.w} height={pic.h} fill="#0b0b10" opacity="0.6"
                mask={`url(#dimmask-${campaign})`} pointer-events="none" data-testid="fog-explored" />
        {/if}
        {#if gridShown}<rect x={pic.x} y={pic.y} width={pic.w} height={pic.h} fill={`url(#grid-${campaign})`} pointer-events="none"
                              data-testid="grid-lines" />{/if}
        {#each drawings as d (d.id)}
          <polyline points={d.points.map((p: number[]) => `${p[0] * scene!.grid},${p[1] * scene!.grid}`).join(" ")}
                    fill="none" stroke={d.color} stroke-width={d.width * scene.grid} stroke-linecap="round" stroke-linejoin="round"
                    stroke-dasharray={d.layer === "gm" ? `${scene.grid / 4} ${scene.grid / 6}` : undefined} data-testid="drawing" />
        {/each}
        {#each templates as t (t.id)}
          <polygon points={t.outline.map((p: number[]) => `${p[0] * scene!.grid},${p[1] * scene!.grid}`).join(" ")}
                   fill={t.color} fill-opacity="0.18" stroke={t.color} stroke-width={scene.grid * 0.04} pointer-events="none"
                   data-testid="template" data-shape={t.shape} />
        {/each}
        {#if tplDraft}
          <polygon points={outline(tplDraft).map((p) => `${p[0] * scene!.grid},${p[1] * scene!.grid}`).join(" ")}
                   fill="#e0583a" fill-opacity="0.12" stroke="#e0583a" stroke-dasharray={`${scene.grid / 6}`}
                   stroke-width={scene.grid * 0.04} pointer-events="none" />
        {/if}
        {#if pen}<polyline points={pen.map((p) => `${p[0] * scene!.grid},${p[1] * scene!.grid}`).join(" ")} fill="none"
                           stroke={penColor} stroke-width={0.08 * scene.grid} stroke-linecap="round" />{/if}
        {#each tokens as t (t.id)}
          {@const g = scene.grid}
          {@const pos = dragTok && dragTok.id === t.id ? { x: dragTok.cx - t.size / 2, y: dragTok.cy - t.size / 2 } : keyed && keyed.id === t.id ? keyed : t}
          {@const r = (t.size * g) / 2}
          {@const hw = healthOf(t)}
          <g transform={`translate(${pos.x * g + r} ${pos.y * g + r})`} class="tok" class:hidden-tok={t.hidden}
             class:gm-tok={t.layer === "gm"} class:fallen={!!t.fallen} data-testid="token" data-name={t.name} data-id={t.id}
             data-health={hw ?? undefined} data-fallen={t.fallen ?? undefined}
             role="button" tabindex="0" aria-pressed={t.id === selected} onkeydown={(e) => tokenKey(e, t)} onblur={settleKeys}
             aria-label={`${t.name}${canMove(t) ? ", arrow keys move it" : ""}`}>
            <circle r={r * 1.2} class="focus-ring" fill="none" stroke-width={g * 0.06} pointer-events="none" />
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
            {#if caughtBy.has(t.id)}<circle r={r * 1.05} fill="none" stroke="#e0583a" stroke-width={g * 0.06}
                                            stroke-dasharray={`${g / 8}`} data-testid="caught" />{/if}
            <!-- health has a shape as well as a colour (T6.13): a hatched bar and a drop when bloodied, a
                 broken ring when hurt, a cross when down -->
            {#if t.hp !== undefined && t.hp !== null && t.hp_max}
              <rect x={-r * 0.8} y={r * 0.78} width={r * 1.6} height={g * 0.12} fill="#300" />
              <rect x={-r * 0.8} y={r * 0.78} width={r * 1.6 * Math.max(0, Math.min(1, t.hp / t.hp_max))} height={g * 0.12}
                    fill={t.hp * 2 <= t.hp_max ? `url(#hatch-${campaign})` : "#3b3"} data-testid="hp-bar" />
            {:else if t.health}
              <circle r={r * 0.98} fill="none" stroke-width={g * 0.05}
                      stroke={t.health === "unhurt" ? "#3b3" : t.health === "hurt" ? "#cc3" : t.health === "bloodied" ? "#d33" : "#555"}
                      stroke-dasharray={t.health === "hurt" ? `${g / 4} ${g / 12}` : t.health === "bloodied" ? `${g / 10} ${g / 14}`
                                        : t.health === "unhurt" ? undefined : `${g / 30} ${g / 12}`} />
            {/if}
            {#if hw === "bloodied"}
              <path d={`M0 ${-g * 0.16} C ${g * 0.1} ${-g * 0.02} ${g * 0.1} ${g * 0.1} 0 ${g * 0.1} C ${-g * 0.1} ${g * 0.1} ${-g * 0.1} ${-g * 0.02} 0 ${-g * 0.16} Z`}
                    transform={`translate(${-r * 0.72} ${-r * 0.66})`} fill="#d33" stroke="#fff" stroke-width={g * 0.025}
                    data-testid="health-mark"><title>bloodied</title></path>
            {:else if hw === "down"}
              <g stroke="#f4f4f4" stroke-width={g * 0.07} stroke-linecap="round" data-testid="health-mark">
                <line x1={-r * 0.5} y1={-r * 0.5} x2={r * 0.5} y2={r * 0.5} /><line x1={r * 0.5} y1={-r * 0.5} x2={-r * 0.5} y2={r * 0.5} />
                <title>down</title></g>
            {/if}
            {#if t.hidden}
              <!-- hidden from players: a dashed edge and a struck-through eye, not only the fade -->
              <circle r={r * 1.0} fill="none" stroke="#f4f4f4" stroke-width={g * 0.03} stroke-dasharray={`${g / 12} ${g / 12}`} />
              <g transform={`translate(${-r * 0.7} ${r * 0.62})`} data-testid="hidden-mark">
                <circle r={g * 0.15} fill="#111" stroke="#f4f4f4" stroke-width={g * 0.02} />
                <path d={`M${-g * 0.09} 0 Q 0 ${-g * 0.08} ${g * 0.09} 0 Q 0 ${g * 0.08} ${-g * 0.09} 0 Z`} fill="none" stroke="#f4f4f4" stroke-width={g * 0.02} />
                <line x1={-g * 0.09} y1={g * 0.08} x2={g * 0.09} y2={-g * 0.08} stroke="#f4f4f4" stroke-width={g * 0.025} />
                <title>hidden from players</title></g>
            {/if}
            {#if (t.conditions ?? []).length}
              <!-- a lettered badge per condition along the top edge (T6.39), so prone and blinded read apart
                   without colour; past four, the last says how many more -->
              {@const cs = t.conditions as string[]}
              {@const shown = cs.length > 4 ? cs.slice(0, 3) : cs}
              {@const bw = g * 0.34}
              <g transform={`translate(${-((Math.min(cs.length, 4) - 1) * bw * 1.06) / 2} ${-r * 0.98})`} data-testid="cond-marks">
                {#each shown as c, i (c)}
                  <g transform={`translate(${i * bw * 1.06} 0)`} data-testid="cond-mark" data-cond={c}>
                    <rect x={-bw / 2} y={-g * 0.13} width={bw} height={g * 0.26} rx={g * 0.06} class="cbadge-box" stroke-width={g * 0.018} />
                    <text text-anchor="middle" dominant-baseline="central" font-size={g * 0.17} font-weight="700" class="cbadge-text">{markOf(c)}</text>
                    <title>{c}</title></g>
                {/each}
                {#if cs.length > 4}
                  <g transform={`translate(${3 * bw * 1.06} 0)`} data-testid="cond-more">
                    <rect x={-bw / 2} y={-g * 0.13} width={bw} height={g * 0.26} rx={g * 0.06} class="cbadge-box" stroke-width={g * 0.018} />
                    <text text-anchor="middle" dominant-baseline="central" font-size={g * 0.16} font-weight="700" class="cbadge-text">+{cs.length - 3}</text>
                    <title>{cs.slice(3).join(", ")}</title></g>
                {/if}
              </g>
            {/if}
            <title>{tokenTip(t, hw)}</title>
          </g>
        {/each}
        {#if isGm && !viewAs && (showWalls || tool === "walls")}
          {@const g = scene.grid}
          {#each lights as l (l.id)}
            <circle cx={l.x * g} cy={l.y * g} r={(l.dim / 5) * g} fill="rgba(255,216,74,0.06)" stroke="rgba(255,216,74,0.5)"
                    stroke-dasharray={`${g / 5}`} pointer-events="none" />
            <circle cx={l.x * g} cy={l.y * g} r={g * 0.15} fill={l.id === selLight ? "#fff" : "#ffd84a"} data-testid="light" />
          {/each}
          {#each segs as w (w.id)}
            <line x1={w.a[0] * g} y1={w.a[1] * g} x2={w.b[0] * g} y2={w.b[1] * g} stroke={w.id === selSeg ? "#fff" : KIND_COLOR[w.kind]}
                  stroke-width={g * (w.id === selSeg ? 0.12 : 0.07)} stroke-linecap="round" opacity="0.85" pointer-events="none"
                  stroke-dasharray={w.secret ? `${g / 8} ${g / 8}` : w.kind === "door" && !w.closed ? `${g / 4} ${g / 6}` : undefined}
                  data-testid="wall" data-kind={w.kind} />
          {/each}
          {#if seg}{#each [seg.a, seg.b] as e}<circle cx={e[0] * g} cy={e[1] * g} r={g * 0.15} fill="#fff" stroke="#111" />{/each}{/if}
          {#if dragEnd && seg}
            {@const o = dragEnd.end === "a" ? seg.b : seg.a}
            <line x1={o[0] * g} y1={o[1] * g} x2={dragEnd.x * g} y2={dragEnd.y * g} stroke="#fff" stroke-width={g * 0.06} />
          {/if}
          {#if tool === "walls" && chain && cursor}
            <line x1={chain[0] * g} y1={chain[1] * g} x2={cursor.x * g} y2={cursor.y * g} stroke={KIND_COLOR[wallKind] ?? "#fff"}
                  stroke-width={g * 0.07} stroke-dasharray={`${g / 6}`} pointer-events="none" />
          {/if}
        {/if}
        {#if tool === "move"}
          {#each shownDoors as d (d.id)}
            {@const g = scene.grid}
            <g data-testid="door" data-id={d.id} data-closed={String(d.closed)} class="door">
              <line x1={d.a[0] * g} y1={d.a[1] * g} x2={d.b[0] * g} y2={d.b[1] * g} stroke={d.closed ? "#8a5a2b" : "#e0c090"}
                    stroke-width={g * 0.14} stroke-dasharray={d.closed ? undefined : `${g / 5} ${g / 8}`} pointer-events="none" />
              <circle cx={((d.a[0] + d.b[0]) / 2) * g} cy={((d.a[1] + d.b[1]) / 2) * g} r={g * 0.2}
                      fill={d.closed ? "#8a5a2b" : "#e0c090"} stroke="#111" stroke-width={g * 0.03}
                      role="button" tabindex="-1" onpointerdown={(e) => { if (e.button !== 0) return; e.stopPropagation(); useDoor(d); }}
                      data-testid="door-handle">
                <title>{d.closed ? "Open" : "Close"} the door{d.locked ? " (locked)" : ""}</title></circle>
              {#if d.locked}
                <text x={((d.a[0] + d.b[0]) / 2) * g} y={((d.a[1] + d.b[1]) / 2) * g + g * 0.09} text-anchor="middle"
                      font-size={g * 0.26} fill="#fff" pointer-events="none" data-testid="door-locked">L</text>
              {/if}
            </g>
          {/each}
        {/if}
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
      {#if unrevealed}
        <!-- a player looking at a map that's all fog gets told why it's dark (T6.15) -->
        <p class="fognote" data-testid="fog-note">{unrevealed}</p>
      {/if}
      {#if showBlock && sel && sel.kind === "monster" && sel.monster && isGm && !viewAs}
        <MonsterBlock {campaign} token={sel} {roll} changed={load} close={() => (showBlock = false)} ownTurn={turnToken === sel.id}
                      target={() => (mtarget ? Number(mtarget) : undefined)} cover={() => mcover || undefined}
                      askSave={(p) => (savePrefill = { ...p, n: (savePrefill?.n ?? 0) + 1 })} />
      {/if}
      </div>
      <div class="under">
        {#if isGm && !viewAs || saves.length}
          <SavePanel {campaign} isGm={isGm && !viewAs} {saves} {templates} scene={scene?.id ?? null} changed={load} prefill={savePrefill}
                     tokens={tokens.filter((t) => t.layer !== "gm" || isGm)} />
        {/if}
        {#if templates.length}
          <div class="stack small-text" data-testid="templates">
            {#each templates as t (t.id)}
              {@const names = tokens.filter((k) => (t.hits ?? []).includes(k.id)).map((k) => k.name)}
              <div class="row" data-testid="tpl-row"><span class="swatch" style:background={t.color}></span>
                <span class="grow">{t.size} ft {t.shape}: {names.length ? names.join(", ") : "no one"}</span>
                {#if isGm && !viewAs || t.by === me}
                  <button class="ghost small" onclick={() => removeTemplate(t.id)} data-testid="tpl-remove">Remove</button>{/if}
              </div>
            {/each}
          </div>
        {/if}
        {#if sel}<TokenPanel {campaign} token={sel} isGm={isGm && !viewAs} {me} changed={load} {roll}
                               targets={tokens.filter((t) => t.id !== sel.id && t.kind !== "pc" && !t.hidden && t.layer !== "gm" && !t.fogged)
                                         .map((t) => ({ id: t.id, name: t.name }))}
                               everyone={tokens.filter((t) => t.id !== sel.id && t.kind !== "marker").map((t) => ({ id: t.id, name: t.name }))}
                               prev={prevSel} bind:showBlock bind:mtarget bind:mcover />
        {:else}<p class="muted small-text pick-hint">Select a token to see it here.</p>{/if}
      </div>
    {:else}
      {#if isGm}
        <!-- first-run guidance for a DM (T6.15): the three things a table needs -->
        <div class="panel firstrun stack" data-testid="no-scene">
          <h3 class="serif">{scenes.length ? "No scene is shown to the table" : "Set the table"}</h3>
          <ol class="steps">
            <li class:done={scenes.length > 0} data-testid="firstrun-map">
              <b>{scenes.length ? "Show a scene." : "Import a map."}</b>
              <span class="muted">{scenes.length ? "Pick one under Scenes and press Show to all." : "Choose one from the map library in the DM's tools, then show it to all."}</span>
              {#if railFolded}<button class="small" onclick={() => (railFolded = false)}>Open the DM's tools</button>{/if}</li>
            <li class:done={players.length > 0} data-testid="firstrun-invite">
              <b>Invite your players.</b><span class="muted">{players.length ? `${players.length} at the table so far.` : "Make an invite link in the Screen and send it to each player."}</span>
              {#if guide}<button class="small" onclick={guide.invite} data-testid="firstrun-invite-open">Make an invite</button>{/if}</li>
            <li class:done={chars.length > 0} data-testid="firstrun-chars">
              <b>Make characters.</b><span class="muted">{chars.length ? `${chars.length} made.` : "Players build their own on the Characters tab; you can make NPC sheets there too."}</span>
              {#if guide}<button class="small" onclick={guide.characters}>Go to Characters</button>{/if}</li>
          </ol>
        </div>
      {:else}
        <p class="muted empty" data-testid="no-scene">The DM hasn't put a map on the table yet. When they do, it shows up here.</p>
      {/if}
    {/if}
    {#if error}<p class="error">{error}</p>{/if}
  </section>
  <aside class="rightrail" aria-label="Initiative and the log">
    {#if scene && initiative && (isGm || initiative.entries.length)}
      <Initiative {campaign} state={initiative} isGm={isGm && !viewAs} mine={mineToken} {tokens} changed={load} />{/if}
    {@render rail?.()}
  </aside>
</div>

<style>
  /* the table (T6.10): the DM's rail, the map filling the height, and a right rail for initiative and the log */
  .tablegrid { display: grid; grid-template-columns: minmax(0, 1fr) 340px; gap: var(--s3); height: 100%; min-height: 0; }
  .tablegrid.gm-grid { grid-template-columns: 260px minmax(0, 1fr) 340px; }
  .tablegrid.gm-grid.folded { grid-template-columns: 3.2rem minmax(0, 1fr) 340px; }
  .leftrail { display: flex; flex-direction: column; gap: var(--s2); min-height: 0; overflow-y: auto; }
  .fold { align-self: flex-start; }
  .gm { flex: none; }
  .gm h4 { color: var(--brass); font-family: var(--serif); font-weight: 600; border-bottom: 1px solid var(--hairline); padding-bottom: 2px; }
  .board { display: flex; flex-direction: column; min-width: 0; min-height: 0; gap: var(--s2); }
  .mapwrap { position: relative; flex: 1 1 0; min-height: 240px; display: flex; flex-direction: column; }
  svg { flex: 1 1 0; width: 100%; min-height: 0; background: var(--void); border-radius: var(--r-panel); touch-action: none;
        cursor: grab; display: block; border: 1px solid var(--hairline);
        box-shadow: 0 0 0 1px var(--void), inset 0 0 40px rgba(0, 0, 0, 0.6); }
  .fognote { position: absolute; left: 50%; top: 50%; transform: translate(-50%, -50%); margin: 0; max-width: 80%;
             text-align: center; padding: var(--s3) var(--s4); border-radius: var(--r-panel); pointer-events: none;
             background: var(--surface); border: 1px solid var(--control); color: var(--text); font-family: var(--serif);
             font-size: var(--fs-md); box-shadow: var(--shadow-float); }
  .rightrail { display: flex; flex-direction: column; gap: var(--s2); min-height: 0; overflow-y: auto; }
  .rightrail > :global(*) { flex: none; }
  .rightrail > :global(.talkbox) { flex: 1 1 auto; min-height: 16rem; }
  .hidden { display: none !important; }
  .scene-title { font-size: var(--fs-md); color: var(--text); margin-right: var(--s2); }
  .tools { gap: var(--s2); }
  .scene { gap: 0.3rem; }
  .vis { gap: var(--s2); }
  .vis label { display: flex; align-items: center; gap: var(--s1); }
  /* lining up the grid (T6.38) and the map upload (T6.37) */
  .gridbox, .upload { border-top: 1px solid var(--hairline); padding-top: var(--s2); gap: var(--s2); }
  .gridbox p { margin: 0; }
  .nudge { gap: var(--s1); flex-wrap: nowrap; }
  .nudge input { width: 5.2rem; }
  .nudge button { min-width: 2rem; }
  .upload .fname { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; max-width: 12rem; }
  .name { flex: 1; text-align: left; overflow: hidden; text-overflow: ellipsis; }
  /* in the sidebar's column a flex: 1 button shrank to a sliver (T6.4): the pick list keeps its size, and a
     scene's name takes its own line above its buttons */
  .pick { flex: none; width: 100%; text-align: left; overflow-wrap: anywhere; }
  .scene .name { flex: 1 1 100%; overflow-wrap: anywhere; white-space: normal; }
  .empty { padding: 3rem 1rem; text-align: center; border: 1px dashed var(--control); border-radius: var(--r-panel); }
  .firstrun { max-width: 36rem; margin: var(--s5) auto; padding: var(--s5); }
  .firstrun h3 { margin: 0; color: var(--brass); font-size: var(--fs-lg); }
  .steps { margin: 0; padding: 0; list-style: none; counter-reset: step; display: flex; flex-direction: column; gap: var(--s4); }
  .steps li { counter-increment: step; display: grid; grid-template-columns: 2rem 1fr; column-gap: var(--s3); row-gap: var(--s1);
              align-items: start; }
  .steps li::before { content: counter(step); grid-row: span 3; display: grid; place-items: center; width: 2rem; height: 2rem;
                      border-radius: 50%; border: 1px solid var(--brass); color: var(--brass); font-family: var(--serif); font-weight: 700; }
  .steps li.done::before { content: "✓"; background: var(--brass); color: var(--on-brass); }
  .steps li.done b { color: var(--muted); }
  .steps li > :global(*) { grid-column: 2; justify-self: start; }
  .drawer-head { display: none; }
  .narrow, .scrim { display: none; }
  input[type="number"] { width: 4.5rem; }
  .feet { font-weight: 600; color: var(--brass); font-variant-numeric: tabular-nums; }
  /* a fixed share of the board, so selecting a token never resizes (and so rescales) the map mid-drag. When
     what's in it runs past the bottom, a brass shadow at the edge says there's more (review L9) */
  .under { display: flex; gap: var(--s3); align-items: flex-start; flex-wrap: wrap; flex: none; height: 24%; min-height: 140px;
           overflow-y: auto; scrollbar-color: var(--control) transparent; scrollbar-width: thin;
           background:
             linear-gradient(var(--ink) 40%, transparent) top / 100% 28px no-repeat local,
             linear-gradient(transparent, var(--ink) 60%) bottom / 100% 28px no-repeat local,
             radial-gradient(farthest-side at 50% 0, rgba(212, 168, 79, 0.45), transparent) top / 100% 12px no-repeat scroll,
             radial-gradient(farthest-side at 50% 100%, rgba(212, 168, 79, 0.45), transparent) bottom / 100% 12px no-repeat scroll; }
  .pick-hint { margin: var(--s2) 0; }
  .under > :global(*) { flex: 1; min-width: 200px; }
  .under > :global(.tp) { flex: 3; order: -1; min-width: 300px; }
  .tok { cursor: pointer; outline: none; }
  .focus-ring { stroke: none; }
  .tok:focus-visible .focus-ring { stroke: #fff; }
  .door circle { cursor: pointer; }
  .swatch { display: inline-block; width: 0.8em; height: 0.8em; border-radius: 2px; }
  .hidden-tok { opacity: 0.45; }
  /* a creature at 0 HP stays on the map, greyed, until the GM removes it (T6.30) */
  .tok.fallen { filter: grayscale(1) brightness(0.7); }
  .spawned { margin: 0; padding-left: 1.1rem; }
  .gm-tok circle { stroke-dasharray: 4 3; }
  .ping { animation: ping 2s ease-out forwards; transform-box: fill-box; transform-origin: center; }
  @keyframes ping { from { opacity: 1; transform: scale(0.3); } to { opacity: 0; transform: scale(1.6); } }
  h4 { margin: 0.4rem 0 0.1rem; }
  /* tablets (T6.14, review L10): the DM's tools become a drawer over the page, so the map keeps the height */
  @media (max-width: 1100px) {
    .tablegrid, .tablegrid.gm-grid, .tablegrid.gm-grid.folded { grid-template-columns: minmax(0, 1fr) 300px; }
    .tablegrid.gm-grid { grid-template-rows: auto minmax(0, 1fr); }
    .leftrail { grid-column: 1 / -1; flex-direction: row; overflow: visible; }
    .wide { display: none; }
    .narrow { display: inline; }
    .fold { align-self: auto; }
    .gm { position: fixed; top: 0; bottom: 0; left: 0; z-index: 35; width: min(22rem, 88vw); overflow-y: auto;
          border-radius: 0 var(--r-panel) var(--r-panel) 0; box-shadow: var(--shadow-float); }
    .drawer-head { display: flex; position: sticky; top: calc(-1 * var(--s4)); z-index: 1; background: var(--surface);
                   margin: calc(-1 * var(--s4)) calc(-1 * var(--s4)) 0; padding: var(--s2) var(--s4); border-bottom: 1px solid var(--hairline); }
    .scrim { display: block; position: fixed; inset: 0; z-index: 34; background: rgba(0, 0, 0, 0.5); }
    .under { height: 30%; }
  }
  @media (max-width: 760px) {
    .tablegrid, .tablegrid.gm-grid, .tablegrid.gm-grid.folded { display: flex; flex-direction: column; height: auto; }
    /* the map takes its own shape, the full width, with no bands above and below (T6.14) */
    .mapwrap { flex: none; min-height: 0; }
    svg { flex: none; height: auto; aspect-ratio: var(--ar); max-height: 78vh; min-height: 200px; }
    .under { height: auto; min-height: 0; background: none; }
    .rightrail { overflow: visible; }
    .leftrail { order: 2; }
    .rightrail { order: 3; }
  }
  @media (max-width: 600px) {
    .tools { flex-wrap: nowrap; overflow-x: auto; padding-bottom: 2px; scrollbar-width: none; }
    .tools > :global(*) { flex: none; }
    .scene-title { display: none; }
    .firstrun { margin: var(--s2) 0; padding: var(--s4); }
  }
  /* condition badges (T6.39): palette colours, so the contrast test covers them (review G12) */
  .cbadge-box { fill: var(--surface); stroke: var(--parch-hi); }
  .cbadge-text { fill: var(--parchment); }
</style>
