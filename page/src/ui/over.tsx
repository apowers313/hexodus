// What lies over a screen until it is closed. It begins under the strip and the line, so STOP stays in reach.
import { type ReactNode, useEffect, useRef } from 'react';
import { createPortal } from 'react-dom';

/** `away`: a press beside it closes it. */
export function Over({ label, away, children }: { label: string; away?: () => void; children: ReactNode }) {
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const before = document.activeElement;
    box.current?.focus({ preventScroll: true });
    // as when the connection is lost (ui/frame.tsx): the screen behind it takes no key
    const main = document.querySelector('main');
    const was = main?.inert === true;
    if (main) main.inert = true;
    return () => {
      if (main) main.inert = was;
      if (before instanceof HTMLElement && before.isConnected) before.focus({ preventScroll: true });
    };
  }, []);
  return createPortal(
    <div
      className="overlay"
      onClick={(e) => {
        if (e.target === e.currentTarget) away?.();
      }}
    >
      <div className="box" role="dialog" aria-modal="true" aria-label={label} tabIndex={-1} ref={box}>
        {children}
      </div>
    </div>,
    document.querySelector('.robot') ?? document.body,
  );
}
