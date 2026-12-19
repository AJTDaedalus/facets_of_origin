// An in-app confirm (T6.12), in place of the browser's confirm(): `await ask({...})` opens the one dialog
// that ConfirmHost draws and resolves true for the action button, false for Cancel, Escape or the backdrop.
export type Ask = { title: string; body?: string; ok: string; danger?: boolean };

export const confirming = $state<{ ask: Ask | null; done: ((yes: boolean) => void) | null }>({ ask: null, done: null });

export function ask(a: Ask): Promise<boolean> {
  confirming.done?.(false);                 // a second question answers the first with no
  return new Promise((resolve) => {
    confirming.ask = a;
    confirming.done = (yes: boolean) => {
      confirming.ask = null;
      confirming.done = null;
      resolve(yes);
    };
  });
}
