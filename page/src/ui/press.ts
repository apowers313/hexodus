// Fingers, mouse and keys: which control is pressed, and when it is let go. Each finger holds its own. A key and its button are one control, found by its mark
// in the page (`data-act` moves while it is pressed, `data-go` goes by itself), so a key works only where its button is.
import type { RobotInfo } from '../contract/http.ts';
import { ACTS, type Controls, isWalk, keysOf, pointerOf } from './controls.ts';

/** Whatever can move the robot, or lets it move: no menu of the browser opens there. */
const MOVERS = '[data-act], [data-go], .hold, .posture, .panel .b, .msg .b, .next .b, #pop .main, #pop .danger';
/** The light buttons begin with the press, as their keys do. The banner's "Clear stop and open gripper" is a click. */
const GOES_AT_ONCE = '.go[data-go]';
const BUTTON = 'button, [role="switch"]';
const within = (target: EventTarget | null, what: string) =>
  target instanceof Element ? target.closest<HTMLElement>(what) : null;
const writes = (el: EventTarget | null) =>
  el instanceof HTMLElement && (/^(INPUT|TEXTAREA)$/.test(el.tagName) || el.isContentEditable);
const types = (el: EventTarget | null) => writes(el) || el instanceof HTMLSelectElement;
/** The sign on the button that a key means, whatever the layout of the keyboard; empty for the digit block. */
const keyOf = ({ key, code }: KeyboardEvent) => {
  if (key === '?') return key; // on some keyboards it lies on a digit or beside them
  if (key.length === 1 && code.startsWith('Numpad')) return ''; // 8 is "ahead" there for many, and no position of the arm
  // with Shift, and on a French keyboard without, the browser reports other characters for the digits
  if (code === 'Minus') return '-';
  if (code === 'Equal') return '=';
  if (code.startsWith('Digit')) return code[5] ?? '';
  // Cyrillic, Greek and the like have the Latin letters on the same keys, and an open input method reports none
  if (code.startsWith('Key') && (key === 'Process' || (key.length === 1 && key > '~')))
    return code[3]?.toLowerCase() ?? '';
  return key.length === 1 ? key.toLowerCase() : key;
};
const isLeft = (id: string) => isWalk(id) || (id.startsWith('body') && id in ACTS);
const LET_GO_FIRST = 300;
const LET_GO = 'Release the walk and body controls first';

export function listen(controls: Controls, info: RobotInfo, showKeys: () => void): () => void {
  const end = new AbortController();
  const { signal } = end;
  const live = controls.robot;
  const keys = keysOf(info);
  /** by the place of the key: the letter may be another one when it goes up */
  const down = new Map<string, string>();
  /** by the pointer: the button that it holds */
  const held = new Map<string, { el: HTMLElement; id: string }>();
  let leftAt = -Infinity;
  /** what pressed last: a finger, the mouse or a pen */
  let kind = '';
  let swallow = false;
  let arrows = false;

  const release = (e: PointerEvent, clicked: boolean) => {
    const from = pointerOf(e);
    const button = held.get(from);
    held.delete(from);
    if (button) controls.letGo(button.id, from, clicked);
    controls.lift(from);
  };
  const forget = (why?: string) => {
    controls.letGoAll(why);
  };
  const forgotten = controls.onLetGo((from) => {
    if (from !== undefined) return;
    held.clear();
    down.clear();
  });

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
      if (!stops && !within(e.target, BUTTON)) return;
      e.preventDefault();
      swallow = true;
      if (stops) live.stop();
      else if (!e.repeat) live.note('Space is STOP. Press Enter to use a button.');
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
    if (id in ACTS) {
      if (key.startsWith('Arrow') && !arrows) {
        arrows = true;
        live.note('Arrow keys tilt the body. W A S D walk.');
      }
      const place = e.code || key;
      if (controls.press(id, `key ${place}`)) down.set(place, id);
      return;
    }
    // the digits and X lie over the left hand, that walks
    const near = controls.drives() || [...down.values()].some(isLeft) || performance.now() - leftAt < LET_GO_FIRST;
    if (!id.startsWith('grip') && near) live.note(LET_GO);
    else controls.go(id);
  };
  const keyup = (e: KeyboardEvent) => {
    if (e.key === 'Shift') controls.setShift(false);
    if (e.key === ' ' && swallow) {
      swallow = false;
      e.preventDefault(); // else the browser presses the button now
    }
    const place = e.code || keyOf(e);
    const id = down.get(place);
    if (id === undefined) return;
    down.delete(place);
    if (isLeft(id)) leftAt = performance.now();
    controls.letGo(id, `key ${place}`);
  };
  const mousedown = (e: MouseEvent) => {
    // a mouse click leaves the keyboard on no button, so that Space can never press it again
    if (!within(e.target, BUTTON)) return;
    e.preventDefault();
    if (document.activeElement instanceof HTMLElement) document.activeElement.blur();
  };
  const pointerdown = (e: PointerEvent) => {
    kind = e.pointerType;
    const goes = within(e.target, GOES_AT_ONCE)?.dataset['go'];
    const from = pointerOf(e);
    if (e.button || held.has(from)) return;
    if (goes) {
      if (!goes.startsWith('grip') && (controls.drives() || [...held.values()].some(({ id }) => isLeft(id))))
        live.note(LET_GO);
      else controls.go(goes);
    }
    const el = within(e.target, '[data-act]');
    const id = el?.dataset['act'];
    if (!el || !id) return;
    if (controls.press(id, from, isWalk(id) && controls.seeing ? controls.shown.steps : 1)) held.set(from, { el, id });
  };
  const pointermove = (e: PointerEvent) => {
    // the release never came, as after something of the system lay over the page
    if (!(e.buttons & 1)) release(e, false);
    const button = held.get(pointerOf(e));
    if (!button) return;
    const box = button.el.getBoundingClientRect();
    const { clientX: x, clientY: y } = e;
    if (x < box.left - 2 || x > box.right + 2 || y < box.top - 2 || y > box.bottom + 2) release(e, false);
  };
  const click = (e: MouseEvent) => {
    // the press of the mouse has begun it already
    const goes = (e.detail === 0 || !within(e.target, GOES_AT_ONCE)) && within(e.target, '[data-go]')?.dataset['go'];
    const act = within(e.target, '[data-act]')?.dataset['act'];
    if (goes) controls.go(goes);
    // Enter, or a screen reader: a press without a release is one step
    else if (act && e.detail === 0 && controls.press(act, 'click')) controls.letGo(act, 'click');
  };
  const contextmenu = (e: MouseEvent) => {
    const quiet = within(e.target, `.sight, .dash, ${MOVERS}`);
    if (quiet) e.preventDefault();
    // A finger that rests on a control asks for the menu, too, and holds on: none opens there.
    if (quiet && kind === 'touch') return;
    forget(); // an open menu may keep the release of a key from the page
  };
  addEventListener('keydown', keydown, { signal });
  addEventListener('keyup', keyup, { signal });
  addEventListener('mousedown', mousedown, { signal });
  addEventListener('pointerdown', pointerdown, { signal });
  addEventListener('pointermove', pointermove, { signal });
  addEventListener('pointerup', (e) => { release(e, true); }, { signal }); // prettier-ignore
  addEventListener('pointercancel', (e) => { release(e, false); }, { signal }); // prettier-ignore
  addEventListener('click', click, { signal });
  addEventListener('contextmenu', contextmenu, { signal });
  addEventListener('blur', () => {
    controls.setFocus(false);
    forget('Controls released: the window lost focus');
  }, { signal }); // prettier-ignore
  addEventListener('focus', () => { controls.setFocus(true); }, { signal }); // prettier-ignore
  addEventListener('pagehide', () => { forget(); }, { signal }); // prettier-ignore
  // Turning a phone moves every button. A bar of the browser or a keyboard that comes and goes only changes the height.
  matchMedia('(orientation: portrait)').addEventListener('change', () => { forget(); }, { signal }); // prettier-ignore
  document.addEventListener('visibilitychange', () => { forget(); }, { signal }); // prettier-ignore
  return () => {
    forgotten();
    end.abort();
  };
}
