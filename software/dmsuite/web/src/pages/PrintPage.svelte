<script lang="ts">
  // The print page (T5.10, DECISIONS P5-D7): chosen codex entries, rendered by the codex's own renderer, laid
  // out for paper. The GM version marks secret blocks; the players' version is what players see, so a
  // handout can't hold a block they haven't been shown. `python -m dmsuite print` saves this page as a PDF,
  // waiting for `data-print-ready`.
  import { onDestroy } from "svelte";
  import { api, token } from "../lib/api";
  import { renderCodex } from "../lib/markdown";

  let { campaign, query }: { campaign: number; query: string } = $props();

  let doc = $state<any>(null);
  let images = $state<Record<string, string>>({});
  let error = $state("");
  let ready = $state(false);
  const enc = (path: string) => path.split("/").map(encodeURIComponent).join("/");

  // Only the newest load lands, and every object URL is released (review P5).
  let seq = 0;
  async function load() {
    const mine = ++seq;
    ready = false; error = "";
    try {
      const d = await api("GET", `/api/campaigns/${campaign}/codex-print?${query}`);
      const imgs: Record<string, string> = {};
      for (const e of d.entries) {
        if (!e.image) continue;
        const res = await fetch(`/api/campaigns/${campaign}/codex-image/${enc(e.path)}`,
                                { headers: { Authorization: `Bearer ${token() ?? ""}` } });
        if (res.ok) imgs[e.path] = URL.createObjectURL(await res.blob());
      }
      if (mine !== seq) { for (const u of Object.values(imgs)) URL.revokeObjectURL(u); return; }
      for (const u of Object.values(images)) URL.revokeObjectURL(u);
      images = imgs; doc = d;
      // ready once the images have decoded, so a PDF saved then has them (review P4)
      await new Promise((r) => requestAnimationFrame(r));
      await Promise.all([...document.querySelectorAll<HTMLImageElement>(".print img")]
        .map((i) => i.decode().catch(() => undefined)));
    } catch (e) { if (mine === seq) error = (e as Error).message; }
    if (mine === seq) ready = true;
  }
  onDestroy(() => { seq++; for (const u of Object.values(images)) URL.revokeObjectURL(u); });
  $effect(() => { query; load(); });
  // links in print are plain text: a reader of paper can't follow them. They print as the entry's title when
  // the version printed may name it, and as words otherwise, never as a slug (T6.15)
  const html = (e: any) => renderCodex(e.text, e.links.map((l: any) => ({ ...l, resolved: null })));
</script>

<div class="print" data-print-ready={ready ? "1" : undefined} data-print-count={doc ? doc.entries.length : undefined} data-testid="print-page">
  <div class="row noprint">
    <a href={`#/campaign/${campaign}`}>Back to the campaign</a>
    <button onclick={() => window.print()} data-testid="print-now">Print</button>
    {#if doc}<span class="muted">{doc.version === "gm" ? "GM version: secret blocks are marked" : "Handout: only what players have been shown"}
      {#if doc.left_out}· {doc.left_out} not shown to players, left out{/if}
      {#if doc.more}· {doc.more} more past the first 200, not printed{/if}</span>{/if}
  </div>
  {#if error}<p class="error">{error}</p>{/if}
  {#if doc}
    <h1 class="title">{doc.title}</h1>
    {#each doc.entries as e (e.path)}
      <article class="sheet" data-testid="print-entry">
        <h2>{e.title}</h2>
        {#if e.kind}<p class="kind">{e.kind}</p>{/if}
        {#if images[e.path]}<img src={images[e.path]} alt={e.title} />{/if}
        <div class="body">{@html html(e)}</div>
      </article>
    {:else}
      <p class="muted" data-testid="print-empty">Nothing to print{doc.version === "players" ? " that players have been shown" : ""}.</p>
    {/each}
    {#if doc.version === "gm"}<p class="foot">GM version. Not for players.</p>{/if}
  {/if}
</div>

<style>
  .print { background: #fbf8f1; color: #1d1a14; padding: 1.5rem 2rem; border-radius: 6px; font-family: Georgia, "Times New Roman", serif; }
  .noprint { margin-bottom: 1rem; font-family: system-ui, sans-serif; }
  .noprint a { color: #7a5a1c; }
  .title { font-size: 1.4rem; border-bottom: 2px solid #7a5a1c; padding-bottom: 0.3rem; }
  .sheet { margin-bottom: 1.5rem; }
  .sheet + .sheet { border-top: 1px solid #c9bfa8; padding-top: 1rem; }
  h2 { margin: 0; color: #5a3f0f; }
  .kind { margin: 0 0 0.5rem; font-style: italic; color: #6b6253; }
  img { max-width: 100%; max-height: 60vh; display: block; margin: 0.5rem 0; }
  .body :global(blockquote) { border-left: 3px solid #8c78c8; margin: 0.5rem 0; padding: 0.2rem 0.8rem; background: #efeaf8; }
  .body :global(table) { border-collapse: collapse; }
  .body :global(td), .body :global(th) { border: 1px solid #c9bfa8; padding: 0.2rem 0.5rem; }
  .foot { font-size: 0.8rem; color: #6b6253; }
  @media print {
    :global(header), .noprint { display: none !important; }
    :global(body), :global(main) { background: #fff !important; margin: 0; padding: 0; max-width: none !important; }
    .print { background: #fff; padding: 0; border-radius: 0; }
    .sheet { break-inside: avoid-page; }
    .sheet + .sheet { break-before: page; border-top: 0; padding-top: 0; }
  }
</style>
