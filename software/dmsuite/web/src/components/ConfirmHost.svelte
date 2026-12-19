<script lang="ts">
  // The one confirm dialog (T6.12). A native <dialog> opened with showModal(): the page behind is inert,
  // Escape and a click on the backdrop answer no, and focus goes back to where it was.
  import { confirming } from "../lib/confirm.svelte";

  let dlg: HTMLDialogElement | undefined = $state();
  let okBtn: HTMLButtonElement | undefined = $state();
  let back: HTMLElement | null = null;
  let openedAt = 0;
  let downOnBackdrop = false;

  $effect(() => {
    const a = confirming.ask;
    if (!dlg) return;
    if (a) {
      // a second question replacing the first gets its focus placed again (review P3)
      if (!dlg.open) { back = document.activeElement as HTMLElement | null; dlg.showModal(); }
      openedAt = performance.now();
      // the safe answer has the focus for a harmful action, the action otherwise
      queueMicrotask(() => (a.danger ? dlg?.querySelector<HTMLButtonElement>("[data-testid=confirm-cancel]") : okBtn)?.focus());
    } else if (!a && dlg.open) {
      dlg.close();
    }
  });
  function answer(yes: boolean) {
    confirming.done?.(yes);
    if (dlg?.open) dlg.close();
    back?.focus?.();
    back = null;
  }
</script>

<dialog bind:this={dlg} class="confirm" aria-labelledby="confirm-title" data-testid="confirm-dialog"
        oncancel={(e) => { e.preventDefault(); answer(false); }}
        onpointerdown={(e) => (downOnBackdrop = e.target === dlg)}
        onclick={(e) => {
          // a backdrop click answers no, but not the second half of a double click on the button that asked,
          // nor a drag that started inside the dialog (review P4)
          if (e.target === dlg && downOnBackdrop && performance.now() - openedAt > 400) answer(false);
        }}>
  {#if confirming.ask}
   <div class="inner">
    <h3 id="confirm-title" class="serif">{confirming.ask.title}</h3>
    {#if confirming.ask.body}<p class="muted">{confirming.ask.body}</p>{/if}
    <div class="row end">
      <button onclick={() => answer(false)} data-testid="confirm-cancel">Cancel</button>
      <button bind:this={okBtn} class={confirming.ask.danger ? "danger fill" : "primary"} onclick={() => answer(true)}
              data-testid="confirm-ok">{confirming.ask.ok}</button>
    </div>
   </div>
  {/if}
</dialog>

<style>
  /* the backdrop is the dialog's own box outside .inner, so a click there is a click on the dialog */
  .confirm { max-width: min(26rem, calc(100vw - 2rem)); padding: 0; color: var(--text); background: var(--surface);
             border: 1px solid var(--control); border-radius: var(--r-panel); box-shadow: var(--shadow-float); }
  .inner { padding: var(--s4) var(--s5); }
  .confirm::backdrop { background: rgba(0, 0, 0, 0.6); }
  h3 { margin: 0 0 var(--s2); }
  p { margin: 0 0 var(--s4); }
  .end { justify-content: flex-end; }
</style>
