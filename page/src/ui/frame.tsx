// The frame every screen shares: the strip with STOP, the line, the menu, pop-overs and announcements.
import { type ReactNode, useEffect, useLayoutEffect, useReducer, useRef, useState, useSyncExternalStore } from 'react';
import { api } from '../robot/api.ts';
import { lost, stateWords, stopInfo } from '../robot/words.ts';
import { type Pop, useApp } from './app.ts';
import { useAsked } from './asked.ts';
import { BannerLine, bannerNow, BannerPanel, isOpen } from './banner.tsx';
import { entries, entryOf } from './screens.ts';
import { useShutDown } from './shut-down.tsx';
import { Sign } from './signs.tsx';
import { play } from './sound.ts';
import { ReplayBar } from './replay.tsx';
import { Bar } from './status.tsx';

export const STOPS_HERE = 'STOP (Esc)';

// ---------------------------------------------------------------- the menu

const askUpdate = () => api.update();
function MenuItems() {
  const { info, path, faultList, go, live } = useApp();
  const here = entryOf(info, path);
  const [update] = useAsked(askUpdate);
  const newer = update?.newest && update.newest.version !== update.running;
  const [why, shutDown] = useShutDown();
  const list = entries(info).map(({ name, to, parts = [] }) => {
    const wrong = faultList.find((f) => f.parts.some((p) => parts.includes(p)));
    return (
      <button type="button" key={to} aria-current={here?.to === to ? 'page' : undefined} onClick={() => go(to)}>
        <span>
          {name}
          {to === '/settings' && newer && <small>Update available</small>}
        </span>
        {wrong && <Sign name={wrong.level} />}
        {to === '/logs' && faultList.length > 0 && <b aria-label={`${faultList.length} active`}>{faultList.length}</b>}
      </button>
    );
  });
  return (
    <>
      {list}
      <button type="button" className="last" aria-disabled={why ? true : undefined} onClick={() => (why ? live.note(why) : shutDown())}>
        <span>Shut down...</span>
        <Sign name="power" />
      </button>
    </>
  ); // prettier-ignore
}
const ROOM = matchMedia('(min-width: 1000px)');
const onRoom = (tell: () => void) => {
  ROOM.addEventListener('change', tell);
  return () => ROOM.removeEventListener('change', tell);
};
/** Beside the screen where there is room, open or not as it was left. On Home and in a narrow window it lies over the screen. */
function useMenu(over: boolean): [beside: boolean, button: ReactNode] {
  const app = useApp();
  const room = useSyncExternalStore(onRoom, () => ROOM.matches) && app.path !== '/';
  const [open, setOpen] = useState(() => localStorage.getItem('menu') !== 'closed');
  const press = (near: HTMLElement) => {
    if (!room) {
      app.pop({ near, ask: false, label: 'Screens', menu: true, body: <MenuItems /> });
      return;
    }
    localStorage.setItem('menu', open ? 'closed' : 'open');
    setOpen(!open);
  };
  return [
    room && open,
    <button key="menu" type="button" className="item menu" aria-expanded={room ? open : over} onClick={(e) => press(e.currentTarget)}>
      <svg className="sign" viewBox="0 0 16 16" aria-hidden="true">
        <path d="M1 3.5h14M1 8h14M1 12.5h14" stroke="currentColor" strokeWidth="2" />
      </svg>
      <span>Menu</span>
    </button>,
  ]; // prettier-ignore
}

// ---------------------------------------------------------------- STOP

/** It acts on the press, not on the release, and never changes. `second`: the one within reach of the thumbs, on an upright phone. */
export function StopButton({ second }: { second?: boolean }) {
  const { pop, live } = useApp();
  const [down, setDown] = useState(false);
  const pressed = useRef(false);
  const act = () => {
    setDown(true);
    setTimeout(() => setDown(false), 300);
    pop(null);
    live.stop();
  };
  return (
    <button type="button" id={second ? undefined : 'stop'} className={`${second ? 'stop2' : 'stop'} ${down ? 'down' : ''}`} aria-label="Stop" aria-keyshortcuts="Escape" title={STOPS_HERE}
      onPointerDown={(e) => {
        e.preventDefault();
        pressed.current = e.pointerType === 'touch';
        act();
      }}
      onTouchStart={() => {
        // while another finger scrolls, a browser tells of this one only here
        if (!pressed.current) act();
        pressed.current = false;
      }}
      onClick={(e) => {
        if (e.detail === 0) act();
      }}
    >
      <b>STOP</b>
    </button>
  ); // prettier-ignore
}

function PopOver({ pop, close }: { pop: Pop; close: () => void }) {
  const box = useRef<HTMLDivElement>(null);
  const { near, menu, ask } = pop;
  // every time: the line may have come or gone, and nothing lies over it
  useLayoutEffect(() => {
    const el = box.current;
    if (!el) return;
    // an upright phone has a second STOP, and nothing lies over that either
    // (in a window enlarged four times Home scrolls and carries it along: there is no room to keep clear of it)
    const top = document.querySelector('.stop2')?.getBoundingClientRect().top;
    const stop = top !== undefined && top > 240 && top < innerHeight ? top : undefined;
    if (menu) {
      el.style.height = stop === undefined ? '' : `${stop - 4 - el.getBoundingClientRect().top}px`;
      return;
    }
    const under = [...document.querySelectorAll('.bar, .msg')].at(-1)?.getBoundingClientRect().bottom ?? 48;
    const r = near?.getBoundingClientRect();
    // inside the padding of the body, which keeps clear of the notch and the home bar
    const edge = getComputedStyle(document.body);
    const [left, right, home] = [edge.paddingLeft, edge.paddingRight, edge.paddingBottom].map((v) => 8 + parseFloat(v)) as [number, number, number]; // prettier-ignore
    const foot = stop === undefined ? home : innerHeight - stop + 4;
    el.style.maxHeight = `${innerHeight - under - 4 - foot}px`;
    const [w, h] = [el.offsetWidth, el.offsetHeight];
    const x = r ? Math.min(r.left, innerWidth - w - right) : (innerWidth - w) / 2;
    const below = r ? r.bottom + 8 : under + 60;
    const y = r && below + h > innerHeight - foot ? r.top - h - 8 : below;
    el.style.left = `${Math.max(left, x)}px`;
    el.style.top = `${Math.max(under + 4, Math.min(y, innerHeight - h - foot))}px`;
  });
  useLayoutEffect(() => {
    const before = document.activeElement;
    box.current?.querySelector<HTMLElement>('button')?.focus({ preventScroll: true });
    return () => {
      if (before instanceof HTMLElement && before.isConnected) before.focus({ preventScroll: true });
    };
  }, []);
  useEffect(() => {
    // the button that opened it closes it by itself
    const away = (e: globalThis.PointerEvent) => {
      if (!(e.target instanceof Node && (box.current?.contains(e.target) || near?.contains(e.target)))) close();
    };
    addEventListener('pointerdown', away);
    return () => removeEventListener('pointerdown', away);
  }, [close, near]);
  return (
    <div id="pop" className={menu ? 'nav over' : undefined} role={menu ? 'navigation' : 'dialog'} aria-label={pop.label} ref={box}>
      {pop.body}
      {!ask && !menu && (
        <button type="button" className="close" onClick={close}>
          Close
        </button>
      )}
    </div>
  ); // prettier-ignore
}

/** Said once: a number that changes in the text does not say it again. */
function useSaid(key: string, text: string): string {
  const [said, setSaid] = useState({ key, text });
  if (said.key !== key) setSaid({ key, text });
  return said.text;
}
/** What a screen reader says at once, and what it says when it has time. */
function Announcements() {
  const { view, faultList, info } = useApp();
  const link = lost(view);
  const failed = view.stop === 'fail';
  const stop = view.stop ? null : stopInfo(view, info, faultList);
  const stopped = stop !== null;
  const warning = faultList.find((f) => f.level === 'warning');
  const caution = faultList.find((f) => f.level === 'caution');
  const words = stateWords(view)[1];
  const [key, text] = failed
    ? ['failed', 'Robot may still be moving. If it moves, turn off its power switch. The robot will drop.']
    : link
      ? ['lost', view.full || 'Connection lost']
      : stop
        ? [stop.title, stop.title]
        : warning
          ? [warning.key, `Warning: ${warning.title}. ${warning.more}`]
          : ['', ''];
  const loud = useSaid(key, text);
  const soft = useSaid(caution?.key ?? '', caution ? `Caution: ${caution.title}. ${caution.more}` : '');
  useEffect(() => {
    if (!failed) return;
    play('unconfirmed');
    const again = setInterval(() => play('unconfirmed'), 2500);
    return () => clearInterval(again);
  }, [failed]);
  useEffect(() => {
    if (link && !failed) play('lost');
  }, [link, failed]);
  useEffect(() => {
    if (stopped) play('stopped');
  }, [stopped]);
  return (
    <>
      <div className="sr" role="alert">
        {loud}
      </div>
      <div className="sr" role="status">
        {view.note?.text ?? words}
      </div>
      <div className="sr" role="status">
        {soft}
      </div>
    </>
  );
}

function Toast() {
  const { view } = useApp();
  const [gone, setGone] = useState(0);
  const note = view.note;
  useEffect(() => {
    if (!note) return;
    const timer = setTimeout(() => setGone(note.id), 3000);
    return () => clearTimeout(timer);
  }, [note]);
  return note && note.id > gone ? <div className="toast">{note.text}</div> : null;
}

export function Frame({
  children,
  start = false,
  pop,
  close,
}: {
  children: ReactNode;
  start?: boolean;
  pop: Pop | null;
  close: () => void;
}) {
  const app = useApp();
  const { view, path, info } = app;
  const [beside, menu] = useMenu(pop?.menu === true);
  const banner = bannerNow(app);
  const open = isOpen(app, banner);
  const dead = lost(view) || view.stop === 'fail';
  const main = useRef<HTMLElement>(null);
  // nothing arrives then, and the seconds since the last contact go on
  const [, again] = useReducer((n: number) => n + 1, 0);
  const silent = lost(view);
  useEffect(() => {
    if (!silent) return;
    const timer = setInterval(again, 1000);
    return () => clearInterval(timer);
  }, [silent]);
  useEffect(() => {
    const root = document.documentElement.dataset;
    root.panel = open ? 'open' : '';
    root.frame = start ? 'start' : 'full';
    root.dead = dead ? 'yes' : '';
  }, [open, start, dead]);
  const screen = entryOf(info, path)?.to === '/media' ? '/media' : path; // another picture leaves the long list where it is
  useEffect(() => {
    main.current?.scrollTo(0, 0);
  }, [screen]);
  // When the control that had the keyboard is gone, the next step gets it, but nothing that moves the robot; not after a mouse click, which leaves it nowhere.
  const had = useRef<Element | null>(null);
  useEffect(() => {
    const forget = () => (had.current = null);
    addEventListener('mousedown', forget);
    return () => removeEventListener('mousedown', forget);
  }, []);
  useEffect(() => {
    if (document.activeElement !== document.body) {
      had.current = document.activeElement;
      return;
    }
    if (!had.current || had.current.isConnected || !document.hasFocus()) return;
    const next = document.querySelector<HTMLElement>(
      '.msg .act, .panel .b:not(.posture), .rows button:not(.posture), .next .b',
    );
    if (next && !next.closest('[inert]')) {
      next.focus({ preventScroll: true });
      had.current = null;
    }
  });
  return (
    <div className="robot">
      {!info.replay && <StopButton />}
      <a className="skip" href="#main" onClick={(e) => {
          e.preventDefault();
          main.current?.focus();
        }}>
        Skip to content
      </a>
      <Bar menu={!start && menu} />
      {!banner && <div className="guard" />}
      <BannerLine banner={banner} open={open} />
      {open && banner && <BannerPanel key={banner.key} banner={banner} />}
      {!start && beside && (
        <nav className="nav" aria-label="Screens">
          <MenuItems />
        </nav>
      )}
      <main id="main" tabIndex={-1} inert={dead && path !== '/'} ref={main}>
        {children}
      </main>
      {info.replay && <ReplayBar />}
      {pop && <PopOver key={pop.label} pop={pop} close={close} />}
      <Toast />
      <Announcements />
    </div>
  ); // prettier-ignore
}
