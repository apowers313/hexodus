// The frame every screen shares: the bar with Stop, the banner, the navigation, pop-overs and announcements.
import { type ReactNode, useEffect, useLayoutEffect, useRef, useState } from 'react';
import { blind, faultCount, lost, other, stateWords, stopInfo } from '../robot/words.ts';
import { clock } from '../robot/media.ts';
import { type App, type Pop, useApp } from './app.ts';
import { BannerLine, bannerNow, BannerPanel, isOpen } from './banner.tsx';
import { Sign } from './signs.tsx';
import { play } from './sound.ts';
import { Meters } from './status.tsx';
import { type Topic, useExplain, servosName } from './values.tsx';
import { cameraOf, scannerOf } from './pictures.tsx';

export const STOPS_HERE = 'Stop (Esc)';

/** The entries this robot has, in the fixed order. */
function entries(app: Pick<App, 'info'>): [name: string, path: string][] {
  const { info } = app;
  const camera = cameraOf(info);
  const scanner = scannerOf(info);
  const more = info.sensors.filter((s) => s !== camera && s !== scanner);
  const list: ([string, string] | false)[] = [
    ['Home', '/'],
    info.actions.includes('walk') && ['Drive', '/drive'],
    camera !== undefined && [camera.title, '/camera'],
    info.joints.some((j) => j.direct) && ['Arm', '/arm'],
    info.joints.some((j) => !j.direct) && [servosName(app), '/legs'],
    scanner !== undefined && [scanner.title, '/lidar'],
    ...more.map((s): [string, string] => [s.title, `/sensors/${s.name}`]),
    ['Sensors', '/sensors'],
    ['Media', '/media'],
    ['Faults', '/faults'],
    ['Log', '/log'],
    ['Settings', '/settings'],
  ];
  return list.filter((e) => e !== false);
}
/** The entry that an address belongs to. */
function entryOf(path: string): string {
  const first = `/${path.split('/')[1] ?? ''}`;
  return first === '/limb' ? '/arm' : first === '/computer' ? '/sensors' : first === '/sensors' ? path : first;
}
/** The name of an entry of the navigation, for the title of the browser and for who hears the page. */
export const entryName = (app: Pick<App, 'info'>, path: string) =>
  entries(app).find(([, to]) => to === entryOf(path))?.[0] ?? '';
function NavItems() {
  const app = useApp();
  const here = entryOf(app.path);
  return entries(app).map(([name, to]) => (
    <button type="button" key={to} aria-current={here === to ? 'page' : undefined} onClick={() => app.go(to)}>
      {name}
    </button>
  ));
}

function Bar({ menu }: { menu: boolean }) {
  const app = useApp();
  const { view, info, faultList, recorder } = app;
  const ask = useExplain();
  const bar = useRef<HTMLElement>(null);
  const [sign, words] = stateWords(view);
  const by = other(view);
  const dark = blind(view);
  // When the line is too short its items move closer together.
  useLayoutEffect(() => {
    const el = bar.current;
    if (!el) return;
    el.className = 'bar';
    for (const closer of ['tight', 'tighter']) {
      if (el.scrollWidth <= el.clientWidth) return;
      el.classList.add(closer);
    }
  });
  const item = (topic: Topic, look: string, inner: ReactNode, label?: string) => (
    <button type="button" className={`item ${look}`} aria-label={label} onClick={(e) => ask(topic, e.currentTarget)}>
      {inner}
    </button>
  );
  const level = faultList[0]?.level;
  const filmed = recorder.seconds();
  return (
    <header className="bar" aria-label="Status" ref={bar}>
      {menu && (
        <button type="button" className="item menu" onClick={(e) => app.pop({ near: e.currentTarget, ask: false, label: 'Menu', body: <Menu /> })}>
          Menu
        </button>
      )}
      <button type="button" className="item nm" onClick={() => app.go('/settings/check')}>
        {info.name}
      </button>
      {item('state', 'st', <><Sign name={sign} /><strong>{words}</strong></>)}
      {!dark && (
        <>
          {by && item('who', 'who', <><Sign name={by.kind === 'assistant' ? 'assistant' : 'device'} />{by.name}</>, `${by.name} is in control`)}
          {item('link', `lk ${view.weak ? 'amber' : ''}`, <><Sign name="link" />{view.weak && view.delay >= 300 && `${view.delay} ms`}</>, `Connection ${view.delay} ms`)}
          <Meters item={item} />
          {filmed !== undefined && item('video', 'vd', <><i className="reddot" />{clock(filmed)}</>, `Recording video, ${clock(filmed)}`)}
          {level && item('faults', 'fl', <span className={`chip ${level}`}><Sign name={level} />{faultList.length}</span>, faultCount(faultList))}
        </>
      )}
    </header>
  ); // prettier-ignore
}
const Menu = () => (
  <>
    <div className="menulist">
      <NavItems />
    </div>
  </>
);

/** It acts on the press, not on the release, and never changes. */
function StopButton({ stop }: { stop: () => void }) {
  const [down, setDown] = useState(false);
  const pressed = useRef(false);
  const act = () => {
    setDown(true);
    setTimeout(() => setDown(false), 300);
    stop();
  };
  return (
    <button type="button" id="stop" className={`stop ${down ? 'down' : ''}`} aria-label="Stop" aria-keyshortcuts="Escape" title={STOPS_HERE}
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

export function PopOver({ pop, close }: { pop: Pop; close: () => void }) {
  const box = useRef<HTMLDivElement>(null);
  const { near } = pop;
  useLayoutEffect(() => {
    const el = box.current;
    if (!el) return;
    const before = document.activeElement;
    const top = document.querySelector('.bar')?.getBoundingClientRect().bottom ?? 64;
    const r = near?.getBoundingClientRect();
    const [w, h] = [el.offsetWidth, el.offsetHeight];
    // inside the padding of the body, which keeps clear of the notch and the home bar
    const edge = getComputedStyle(document.body);
    const [left, right, foot] = [edge.paddingLeft, edge.paddingRight, edge.paddingBottom].map((v) => 8 + parseFloat(v)) as [number, number, number]; // prettier-ignore
    const x = r ? Math.min(r.left, innerWidth - w - right) : (innerWidth - w) / 2;
    const below = r ? r.bottom + 8 : top + 60;
    const y = r && below + h > innerHeight - foot ? r.top - h - 8 : below;
    el.style.left = `${Math.max(left, x)}px`;
    el.style.top = `${Math.max(top + 4, Math.min(y, innerHeight - h - foot))}px`;
    el.querySelector<HTMLElement>('button')?.focus({ preventScroll: true });
    return () => {
      if (before instanceof HTMLElement && before.isConnected) before.focus({ preventScroll: true });
    };
  }, [near]);
  useEffect(() => {
    const away = (e: globalThis.PointerEvent) => {
      if (!(e.target instanceof Element) || !box.current?.contains(e.target)) close();
    };
    addEventListener('pointerdown', away);
    return () => removeEventListener('pointerdown', away);
  }, [close]);
  return (
    <div id="pop" role="dialog" aria-label={pop.label} ref={box}>
      {pop.body}
      {!pop.ask && (
        <button type="button" className="close" onClick={close}>
          Close
        </button>
      )}
    </div>
  );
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
  const [words] = [stateWords(view)[1]];
  const [key, text] = failed
    ? ['failed', 'Robot may still be moving. If it moves, turn off its power switch. The robot will drop.']
    : link
      ? ['lost', 'Connection lost']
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

export function Frame({ children, start = false }: { children: ReactNode; start?: boolean }) {
  const app = useApp();
  const { view, live, path } = app;
  const banner = bannerNow(app);
  const open = isOpen(app, banner);
  const dead = lost(view) || view.stop === 'fail';
  const main = useRef<HTMLElement>(null);
  useEffect(() => {
    const root = document.documentElement.dataset;
    root.panel = open ? 'open' : '';
    root.frame = start ? 'start' : 'full';
    root.dead = dead ? 'yes' : '';
  }, [open, start, dead]);
  const screen = path.startsWith('/media/') ? '/media' : path; // another picture leaves the long list where it is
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
    const next = document.querySelector<HTMLElement>('.panel .b, .strip button, .next .b');
    if (next && !next.closest('[inert]')) {
      next.focus({ preventScroll: true });
      had.current = null;
    }
  });
  return (
    <div className="robot">
      <StopButton stop={() => {
          app.pop(null);
          live.stop();
        }}
      />
      <a className="skip" href="#main" onClick={(e) => {
          e.preventDefault();
          main.current?.focus();
        }}>
        Skip to content
      </a>
      <Bar menu={!start} />
      <div className="guard" />
      <BannerLine banner={banner} open={open} />
      {open && banner && <BannerPanel key={banner.key} banner={banner} />}
      {!start && (
        <nav className="nav" aria-label="Screens">
          <NavItems />
        </nav>
      )}
      <main id="main" tabIndex={-1} inert={dead} ref={main}>
        {children}
      </main>
      <Toast />
      <Announcements />
    </div>
  ); // prettier-ignore
}
