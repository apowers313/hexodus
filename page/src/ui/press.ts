// The one place that says when a pressed motion control has been let go. A control that was let go must be pressed again.
import type { Live, Motion } from '../robot/live.ts';

interface Pressed {
  el: HTMLElement;
  since: number;
  key: boolean;
}
let pressed: Pressed | null = null;
let live: Live | null = null;
const alsoLetGo = new Set<() => void>();

export function press(el: HTMLElement, motion: Motion | undefined, key = false): boolean {
  if (pressed || !motion || !live?.move(motion)) return false;
  pressed = { el, since: performance.now(), key };
  return true;
}
/** A click without a press, or the Step mode: one bounded movement that ends by itself. */
export function stepOnce(motion: Motion | undefined) {
  if (!pressed && motion) live?.move(motion);
}
export function letGo() {
  for (const end of alsoLetGo) end();
  if (!pressed) return;
  const { since } = pressed;
  const steering = live?.view.motion?.kind === 'steer';
  pressed = null;
  if (live?.view.motion) {
    live.letGo();
    if (performance.now() - since < 300 && !steering) live.note('Press and hold to move');
  }
}
/** Runs when the mouse, the keys or the window let go of everything. */
export function onLetGo(end: () => void) {
  alsoLetGo.add(end);
  return () => void alsoLetGo.delete(end);
}

/** The window lost the user: whatever moves on a press or by a run of steps ends. */
function away() {
  letGo();
  live?.letGo();
}
function outside(event: PointerEvent) {
  if (!pressed || pressed.key) return;
  const box = pressed.el.getBoundingClientRect();
  const { clientX: x, clientY: y } = event;
  if (x < box.left - 2 || x > box.right + 2 || y < box.top - 2 || y > box.bottom + 2) letGo();
}

/** One press of Enter is one click: a browser sends another click for every repeat of the key. */
function onceEach(event: KeyboardEvent) {
  if (event.repeat && event.key === 'Enter' && event.target instanceof HTMLButtonElement) event.preventDefault();
}

export function listen(to: Live): () => void {
  live = to;
  const end = new AbortController();
  const { signal } = end;
  addEventListener('pointerup', letGo, { signal });
  addEventListener('pointercancel', letGo, { signal });
  addEventListener('pointermove', outside, { signal });
  addEventListener('keyup', letGo, { signal });
  addEventListener('keydown', onceEach, { signal });
  addEventListener('contextmenu', letGo, { signal });
  addEventListener('blur', away, { signal });
  addEventListener('pagehide', away, { signal });
  addEventListener('resize', away, { signal });
  document.addEventListener('visibilitychange', away, { signal });
  return () => {
    end.abort();
    pressed = null;
    live = null;
  };
}
