// Mouse and keys: which control is pressed, and when it is let go. A key and its button are one control, found by its mark
// in the page (`data-act` moves while it is pressed, `data-go` goes by itself), so a key works only where its button is.
import type { RobotInfo } from '../contract/http.ts';
import { ACTS, type Controls, isWalk, keysOf } from './controls.ts';

const alsoLetGo = new Set<() => void>();
/** Runs when the mouse, the keys or the window let go of everything. */
export function onLetGo(end: () => void) {
  alsoLetGo.add(end);
  return () => void alsoLetGo.delete(end);
}

/** Whatever can move the robot, or lets it move. Space never presses it. */
const MOVERS = '[data-act], [data-go], .hold, .panel .b, .msg .b, .next .b, #pop .main, #pop .red';
const BUTTON = 'button, [role="switch"]';
const within = (target: EventTarget | null, what: string) =>
  target instanceof Element ? target.closest<HTMLElement>(what) : null;
const writes = (el: EventTarget | null) =>
  el instanceof HTMLElement && (/^(INPUT|TEXTAREA)$/.test(el.tagName) || el.isContentEditable);
const types = (el: EventTarget | null) => writes(el) || el instanceof HTMLSelectElement;
/** Digits and - go by their place, because with Shift the browser reports another character. */
const keyOf = (e: KeyboardEvent) =>
  e.code === 'Minus'
    ? '-'
    : e.code.startsWith('Digit')
      ? (e.code[5] ?? '')
      : e.key.length === 1
        ? e.key.toLowerCase()
        : e.key;
const isLeft = (id: string) => isWalk(id) || (id.startsWith('body') && id in ACTS);
const LET_GO_FIRST = 300;

export function listen(controls: Controls, info: RobotInfo, showKeys: () => void): () => void {
  const end = new AbortController();
  const { signal } = end;
  const live = controls.robot;
  const keys = keysOf(info);
  const down = new Map<string, string>();
  /** the button that the mouse holds */
  let button: { el: HTMLElement; id: string } | null = null;
  let leftAt = -Infinity;
  let swallow = false;
  let arrows = false;

  const release = () => {
    for (const also of alsoLetGo) also();
    if (button) controls.letGo(button.id, 'mouse');
    button = null;
    controls.endDrag();
  };
  /** The one way in which everything ends that is no release: after it no release may ever arrive. */
  const forget = (why?: string) => {
    for (const also of alsoLetGo) also();
    button = null;
    down.clear();
    controls.setShift(false);
    controls.letGoAll(why);
  };

  const keydown = (e: KeyboardEvent) => {
    if (e.key === 'Shift') {
      controls.setShift(true);
      return;
    }
    if (e.key === 'Escape') return; // the page's own matter: it may also close a pop-over
    if (e.ctrlKey || e.metaKey || e.altKey) {
      forget(); // a shortcut of the browser is never a key for the robot
      return;
    }
    if (e.key === ' ' && !writes(e.target)) {
      const stops = controls.moving();
      if (!stops && !within(e.target, MOVERS)) return;
      e.preventDefault();
      swallow = true;
      if (stops) live.stop();
      else if (!e.repeat) live.note('Enter presses a button. Space is for STOP.');
      return;
    }
    if (e.key === 'Enter' && e.repeat && within(e.target, BUTTON)) {
      e.preventDefault(); // one press of Enter is one click
      return;
    }
    if (types(e.target)) return;
    const key = keyOf(e);
    const id = keys.get(key);
    if (!id) {
      if (key === '?' && !document.querySelector('#pop')) {
        forget();
        showKeys();
      }
      return;
    }
    const here = document.querySelector(`[data-act="${id}"], [data-go="${id}"]`);
    // an arrow scrolls a screen that has no buttons for it
    if (here || !key.startsWith('Arrow')) e.preventDefault();
    if (e.repeat || document.querySelector('#pop')) return;
    if (!here) {
      if (!key.startsWith('Arrow')) live.note(controls.whyNotHere(id, location.pathname));
      return;
    }
    if (!controls.shown.keys) {
      live.note('Keyboard control is off');
      return;
    }
    if (id in ACTS) {
      if (key.startsWith('Arrow') && !arrows) {
        arrows = true;
        live.note('Arrow keys tilt the body. W A S D walk.');
      }
      if (controls.press(id, `key ${key}`)) down.set(key, id);
      return;
    }
    // the digits and X lie over the left hand, that walks
    const near = [...down.values()].some(isLeft) || performance.now() - leftAt < LET_GO_FIRST;
    if (!id.startsWith('grip') && near) live.note('Let go of the walking and body keys first');
    else controls.go(id);
  };
  const keyup = (e: KeyboardEvent) => {
    if (e.key === 'Shift') controls.setShift(false);
    if (e.key === ' ' && swallow) {
      swallow = false;
      e.preventDefault(); // else the browser presses the button now
    }
    const key = keyOf(e);
    const id = down.get(key);
    if (id === undefined) return;
    down.delete(key);
    if (isLeft(id)) leftAt = performance.now();
    controls.letGo(id, `key ${key}`);
  };
  const mousedown = (e: MouseEvent) => {
    // a mouse click leaves the keyboard on no button, so that Space can never press it again
    if (!within(e.target, BUTTON)) return;
    e.preventDefault();
    if (document.activeElement instanceof HTMLElement) document.activeElement.blur();
  };
  const pointerdown = (e: PointerEvent) => {
    const el = within(e.target, '[data-act]');
    const id = el?.dataset['act'];
    if (!el || !id || e.button || button) return;
    if (controls.press(id, 'mouse', isWalk(id) && controls.seeing ? controls.shown.steps : 1)) button = { el, id };
  };
  const pointermove = (e: PointerEvent) => {
    if (!button) return;
    const box = button.el.getBoundingClientRect();
    const { clientX: x, clientY: y } = e;
    if (x < box.left - 2 || x > box.right + 2 || y < box.top - 2 || y > box.bottom + 2) release();
  };
  const click = (e: MouseEvent) => {
    const goes = within(e.target, '[data-go]')?.dataset['go'];
    const act = within(e.target, '[data-act]')?.dataset['act'];
    if (goes) controls.go(goes);
    // Enter, or a screen reader: a press without a release is one step
    else if (act && e.detail === 0 && controls.press(act, 'click')) controls.letGo(act, 'click');
  };
  const contextmenu = (e: MouseEvent) => {
    forget(); // an open menu may keep the release of a key from the page
    if (within(e.target, `.pane, ${MOVERS}`)) e.preventDefault();
  };
  addEventListener('keydown', keydown, { signal });
  addEventListener('keyup', keyup, { signal });
  addEventListener('mousedown', mousedown, { signal });
  addEventListener('pointerdown', pointerdown, { signal });
  addEventListener('pointermove', pointermove, { signal });
  addEventListener('pointerup', release, { signal });
  addEventListener('pointercancel', release, { signal });
  addEventListener('click', click, { signal });
  addEventListener('contextmenu', contextmenu, { signal });
  addEventListener('blur', () => {
    controls.setFocus(false);
    forget('Let go: this window lost the keyboard');
  }, { signal }); // prettier-ignore
  addEventListener('focus', () => { controls.setFocus(true); }, { signal }); // prettier-ignore
  addEventListener('pagehide', () => { forget(); }, { signal }); // prettier-ignore
  addEventListener('resize', () => { forget(); }, { signal }); // prettier-ignore
  document.addEventListener('visibilitychange', () => { forget(); }, { signal }); // prettier-ignore
  return () => {
    end.abort();
  };
}
