// Keyboard for role="tab" buttons (review L11): arrow keys, Home and End move along the tablist and select
// the tab they land on; only the selected tab is in the Tab order (a roving tabindex). A horizontal tablist (the
// default) leaves Up and Down to the page, and a vertical one Left and Right (review P6).
export function tabKeys(ev: KeyboardEvent): void {
  const list = (ev.currentTarget as HTMLElement);
  const vertical = list.getAttribute("aria-orientation") === "vertical";
  const keys = vertical ? ["ArrowUp", "ArrowDown", "Home", "End"] : ["ArrowLeft", "ArrowRight", "Home", "End"];
  if (!keys.includes(ev.key)) return;
  const tabs = [...list.querySelectorAll<HTMLButtonElement>('[role="tab"]')].filter((t) => !t.disabled && t.offsetParent !== null);
  const at = tabs.indexOf(document.activeElement as HTMLButtonElement);
  if (at < 0 || !tabs.length) return;
  ev.preventDefault();
  const n = tabs.length;
  const to = ev.key === "Home" ? 0 : ev.key === "End" ? n - 1
    : ev.key === "ArrowLeft" || ev.key === "ArrowUp" ? (at - 1 + n) % n : (at + 1) % n;
  tabs[to].focus();
  tabs[to].click();
}
