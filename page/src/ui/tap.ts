// A tap belongs to its own finger. A browser makes a click only from a finger that is alone on the glass, so beside a held
// control no other button would work. Here the press and release of one finger inside a button make the click, for every
// button of the website; the browser's own click then does not come. Mouse, Enter, Space and a screen reader click as ever.

const buttonAt = (target: EventTarget | null) =>
  target instanceof Element ? target.closest<HTMLElement>('button, [role="switch"]') : null;

export function listenToTaps(): () => void {
  const end = new AbortController();
  const options = { signal: end.signal, capture: true, passive: false };
  /** by the number of the finger: the button that it came down on */
  const down = new Map<number, HTMLElement>();
  const touchstart = (e: TouchEvent) => {
    for (const { identifier, target } of e.changedTouches) {
      const button = buttonAt(target);
      if (button) down.set(identifier, button);
    }
  };
  const touchend = (e: TouchEvent) => {
    for (const { identifier, clientX, clientY } of e.changedTouches) {
      const button = down.get(identifier);
      down.delete(identifier);
      // what cannot be prevented any more was the end of scrolling
      if (!button || !e.cancelable) continue;
      e.preventDefault();
      if (button.matches(':disabled') || !button.contains(document.elementFromPoint(clientX, clientY))) continue;
      // the same three that a browser makes, and in the button itself: what stands there afterward gets none of them
      for (const type of ['mousedown', 'mouseup', 'click'])
        button.dispatchEvent(
          new MouseEvent(type, { bubbles: true, cancelable: true, view: window, detail: 1, clientX, clientY }),
        );
    }
  };
  addEventListener('touchstart', touchstart, { ...options, passive: true });
  addEventListener('touchend', touchend, options);
  // the browser scrolls, or something of the system came between
  for (const type of ['touchcancel', 'pointercancel']) addEventListener(type, () => { down.clear(); }, options); // prettier-ignore
  return () => {
    end.abort();
  };
}
