<script lang="ts">
  // The GM's map library (T5.1, T5.2): mapgen recipes with Render buttons and their state, and every map
  // file under maps/ with a thumbnail and an Import button. Renders run on the server one at a time.
  import { api } from "../lib/api";
  import { thumbUrl } from "../lib/assets";

  type Recipe = { path: string; outputs: { png: string; dd2vtt: string } | null; stale: boolean };
  type Job = { id: number; path: string; draft: boolean; state: string; error: string | null };
  type MapFile = { path: string; imported: boolean };

  let { campaign, changes = 0, library, onimport }: {
    campaign: number; changes?: number; library: MapFile[]; onimport: (path: string) => void } = $props();

  let recipes = $state<Recipe[]>([]);
  let jobs = $state<Job[]>([]);
  let thumbs = $state<Record<string, string>>({});
  let error = $state("");
  let busy = $state(false);

  async function load() {
    try {
      const [r, j] = await Promise.all([api("GET", `/api/campaigns/${campaign}/map-recipes`),
                                        api("GET", `/api/campaigns/${campaign}/map-renders`)]);
      recipes = r; jobs = j;
    } catch (e) { error = (e as Error).message; }
  }
  $effect(() => { changes; load(); });

  // One request per file and finished render (review M1, M2): `asked` isn't reactive, so writing `thumbs`
  // doesn't re-run this, and a file's thumbnail is asked for again only when a render of it is done.
  type Job2 = Job & { outputs?: { png: string; dd2vtt: string } | null };
  const stamp = (path: string) => Math.max(0, ...(jobs as Job2[]).filter((j) => j.state === "done" &&
    (j.outputs?.dd2vtt === path || j.outputs?.png === path)).map((j) => j.id));
  const asked = new Set<string>();
  $effect(() => {
    for (const m of library) {
      const key = `${stamp(m.path)}/${m.path}`;
      if (asked.has(key)) continue;
      asked.add(key);
      thumbUrl(campaign, m.path).then((u) => {
        const old = thumbs[m.path];
        thumbs = { ...thumbs, [m.path]: u };
        if (old) URL.revokeObjectURL(old);
      }).catch(() => {});
    }
  });
  $effect(() => () => { for (const u of Object.values(thumbs)) URL.revokeObjectURL(u); });

  // the newest job for each recipe
  const lastJob = (path: string) => jobs.find((j) => j.path === path);
  const fromRecipe = $derived(new Set(recipes.flatMap((r) => r.outputs ? [r.outputs.dd2vtt, r.outputs.png] : [])));   // review M14
  const others = $derived(library.filter((m) => !fromRecipe.has(m.path)));
  const imported = (path: string) => library.find((m) => m.path === path)?.imported ?? false;

  async function render(path: string, draft: boolean) {
    error = ""; busy = true;
    try { await api("POST", `/api/campaigns/${campaign}/map-recipes/render`, { path, draft }); await load(); }
    catch (e) { error = (e as Error).message; }
    finally { busy = false; }
  }
</script>

<div class="stack lib" data-testid="map-library">
  {#if error}<p class="error small-text">{error}</p>{/if}
  {#if recipes.length}<h5>Recipes</h5>{/if}
  {#each recipes as r (r.path)}
    {@const j = lastJob(r.path)}
    {@const active = j && (j.state === "queued" || j.state === "running")}
    <div class="item" data-testid="recipe-row">
      {#if r.outputs && thumbs[r.outputs.dd2vtt]}
        <img src={thumbs[r.outputs.dd2vtt]} alt="" class="thumb" />
      {:else}<div class="thumb none">no map yet</div>{/if}
      <div class="stack grow">
        <span class="small-text name">{r.path}</span>
        {#if active}<span class="tag" data-testid="render-state">{j!.state}{j!.draft ? " (draft)" : ""}…</span>
        {:else if j?.state === "failed"}<span class="error small-text" data-testid="render-error">{j.error}</span>
        {:else if r.stale}<span class="muted small-text">the recipe changed since this render</span>{/if}
        <div class="row">
          <button class="small ghost" disabled={busy || !!active} onclick={() => render(r.path, true)} data-testid="render-draft">Draft</button>
          <button class="small ghost" disabled={busy || !!active} onclick={() => render(r.path, false)} data-testid="render-full"
                  title="A full render can take a minute or more">Render</button>
        </div>
        {#if r.outputs}
          <div class="row" data-testid="library-row">
            <span class="muted small-text name grow">{r.outputs.dd2vtt}</span>
            <button class="small" class:ghost={imported(r.outputs.dd2vtt)} onclick={() => onimport(r.outputs!.dd2vtt)}
                    data-testid="library-import">{imported(r.outputs.dd2vtt) ? "Import again" : "Import"}</button>
          </div>
        {/if}
      </div>
    </div>
  {/each}
  {#if others.length}<h5>Map files</h5>{/if}
  {#each others as m (m.path)}
    <div class="item" data-testid="library-row">
      {#if thumbs[m.path]}<img src={thumbs[m.path]} alt="" class="thumb" />
      {:else}<div class="thumb none"></div>{/if}
      <span class="name small-text grow">{m.path}</span>
      <button class="small" class:ghost={m.imported} onclick={() => onimport(m.path)} data-testid="library-import">
        {m.imported ? "Import again" : "Import"}</button>
    </div>
  {/each}
  {#if !library.length && !recipes.length}<p class="muted small-text">No maps or recipes under maps/ in the campaign folder.</p>{/if}
</div>

<style>
  .item { display: flex; gap: 0.5rem; align-items: center; }
  .thumb { width: 64px; height: 44px; object-fit: cover; border-radius: 4px; border: 1px solid var(--line); flex: none; }
  .thumb.none { display: grid; place-items: center; font-size: 0.65rem; color: var(--muted); }
  .grow { flex: 1; min-width: 0; }
  .name { overflow-wrap: anywhere; }
  h5 { margin: 0.4rem 0 0; }
</style>
