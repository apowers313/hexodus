// The page: signed in or not, which screen, and the keys that work everywhere.
import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useMemo,
  useReducer,
  useRef,
  useState,
  useSyncExternalStore,
} from 'react';
import type { SessionInfo } from './contract/http.ts';
import { api, Refused } from './robot/api.ts';
import { begin, type Session } from './robot/session.ts';
import { jointOf, lost, refusal } from './robot/words.ts';
import { Home } from './screens/home.tsx';
import { FILTERS, Logs } from './screens/logs.tsx';
import { Media } from './screens/media.tsx';
import { SensorScreen } from './screens/sensor.tsx';
import { Sensors } from './screens/sensors.tsx';
import { Robot } from './screens/robot.tsx';
import { Settings } from './screens/settings/settings.tsx';
import { SetupClosed, SetUp } from './screens/set-up.tsx';
import { FirstUse, SignIn } from './screens/sign-in.tsx';
import { type App, AppContext, type Choices, type Pop, useApp } from './ui/app.ts';
import { said } from './ui/asked.ts';
import { Button, Open } from './ui/buttons.tsx';
import { KEEP_OPEN } from './ui/banner.tsx';
import { Controls } from './ui/controls.ts';
import { Frame } from './ui/frame.tsx';
import { shortcuts } from './ui/groups.tsx';
import { listen } from './ui/press.ts';
import { type Off, ShutDown } from './ui/shut-down.tsx';
import { entryOf, GROUPS, isGroup, isStep, leadsTo, otherSensors } from './ui/screens.ts';
import { awakeOn } from './ui/look.ts';
import { play } from './ui/sound.ts';

const titleOf = (robot: string) => `${robot} - Hexodus`;

export function Page() {
  const [session, setSession] = useState<Session>();
  const [robot, setRobot] = useState('');
  const [phase, setPhase] = useState<'asking' | 'sign-in' | 'in' | NonNullable<SessionInfo['setup']>>('asking');
  const [note, setNote] = useState('');
  const [off, setOff] = useState<Off>();
  const [trouble, setTrouble] = useState('');
  const current = useRef<Session>(undefined);
  const entering = useRef(false);
  const leave = useCallback(() => {
    current.current?.end();
    current.current = undefined;
    setSession(undefined);
    setPhase('sign-in');
  }, []);

  const enter = useCallback(async () => {
    if (entering.current || current.current) return; // one session: a slow robot answers every question in the end
    entering.current = true;
    try {
      const about = await api.session();
      setRobot(about.name);
      document.title = titleOf(about.name);
      setTrouble('');
      if (!about.signed_in) {
        setPhase(about.setup ?? 'sign-in');
        return;
      }
      const made = await begin({
        signedOut: leave,
        lostWhileMoving: () => play('taken'),
        faultsBegan: (faults) => play(faults.some((f) => f.level === 'warning') ? 'warning' : 'caution'),
      });
      current.current = made;
      setSession(made);
      setPhase('in');
      setNote('');
    } catch (error) {
      setTrouble(
        error instanceof Refused && error.code !== 'no_answer' ? error.message : 'Robot not responding. Retrying...',
      );
    } finally {
      entering.current = false;
    }
  }, [leave]);
  useEffect(() => {
    const soon = setTimeout(() => void enter(), 0);
    return () => clearTimeout(soon);
  }, [enter]);
  // until the first answer the page keeps asking
  useEffect(() => {
    if (!trouble) return;
    const timer = setInterval(() => void enter(), 3000);
    return () => clearInterval(timer);
  }, [trouble, enter]);

  const again = useCallback(
    (why = '') => {
      setNote(why);
      void enter();
    },
    [enter],
  );
  /** `why`: what the robot could not do when it signed this browser out */
  const signedOut = useCallback(
    (why: string) => {
      setNote(why);
      leave();
    },
    [leave],
  );
  const turnedOff = useCallback(
    (how: Off) => {
      leave();
      setOff(how);
    },
    [leave],
  );
  const back = useCallback(() => {
    setOff(undefined);
    void enter();
  }, [enter]);
  if (off) return <ShutDown robot={robot} off={off} back={back} />;
  if (phase === 'code' || phase === 'own_wifi') return <SetUp key={phase} robot={robot} way={phase} enter={again} />;
  if (phase === 'closed') return <SetupClosed robot={robot} enter={again} />;
  if (phase === 'sign-in') return <SignIn key={note} robot={robot} enter={() => void enter()} note={note} />;
  if (phase === 'in' && session) return <Inside session={session} signedOut={signedOut} off={turnedOff} />;
  return (
    <main className="plain" role="status">
      <p>{trouble || 'Connecting...'}</p>
    </main>
  );
}

function usePath(): [string, (to: string) => void] {
  const path = useSyncExternalStore(
    (tell) => {
      addEventListener('popstate', tell);
      return () => removeEventListener('popstate', tell);
    },
    () => location.pathname,
  );
  const go = useCallback((to: string) => {
    if (to === location.pathname) return;
    if (isStep(location.pathname, to)) history.pushState(null, '', to);
    else history.replaceState(null, '', to);
    dispatchEvent(new PopStateEvent('popstate'));
  }, []);
  return [path, go];
}
/** What an address asks for that another robot has. */
const LACKS: Record<string, string> = {
  media: 'This robot has no camera',
};
function Screen({ path }: { path: string }) {
  const { info } = useApp();
  const [, screen = '', rest = ''] = path.split('/');
  const lacks = !entryOf(info, path)
    ? (LACKS[screen] ?? 'Page not found')
    : screen === 'robot' && rest && !jointOf(info, rest)
      ? 'Servo not found'
      : (screen === 'settings' && rest && !isGroup(rest)) || (screen === 'logs' && !FILTERS.includes(rest))
        ? 'Page not found'
        : '';
  if (lacks)
    return (
      <div className="noscan">
        <p>{lacks}</p>
        <Open to="/">Home</Open>
      </div>
    );
  switch (screen) {
    case 'robot':
      return <Robot joint={rest} />;
    case 'sensors':
    case 'computer':
      return rest ? <SensorScreen key={rest} name={rest} /> : <Sensors computer={screen === 'computer'} />;
    case 'media':
      return <Media name={rest} />;
    case 'logs':
      return <Logs filter={rest} />;
    case 'settings':
      return <Settings group={isGroup(rest) ? rest : ''} />;
    default:
      return <Home />;
  }
}

interface Ends {
  session: Session;
  signedOut: (why: string) => void;
  off: App['off'];
}
function Inside({ session, signedOut, off }: Ends) {
  const { live, info } = session;
  const view = useSyncExternalStore(live.subscribe, live.get);
  const [asks, setPath] = usePath();
  const path = leadsTo(info, asks);
  useLayoutEffect(() => {
    if (path !== asks) history.replaceState(null, '', path); // an old address
  }, [path, asks]);
  const [choices, choose] = useReducer((old: Choices, change: Partial<Choices>) => ({ ...old, ...change }), {});
  const [pop, setPopNow] = useState<Pop | null>(null);
  const seenKey = `used ${info.name}`;
  const [used, setUsed] = useState(() => localStorage.getItem(seenKey) === 'yes');
  const { state } = view;

  const [controls] = useState(() => new Controls(session));
  useEffect(() => controls.start(), [controls]);
  // whatever lies over the screen lets go of the robot: it is never driven with the pictures covered
  const setPop = useCallback(
    (next: Pop | null) => {
      if (next) controls.letGoAll();
      // a second press on what opened it closes it
      setPopNow((now) => (next?.near && !next.ask && now?.near === next.near ? null : next));
    },
    [controls],
  );
  // before the page is seen: from then on every key counts, Esc above all. A recording has nothing that a key could move or stop
  const played = info.replay !== undefined;
  useLayoutEffect(
    () => (played ? undefined : listen(controls, info, () => setPop(shortcuts(info)))),
    [controls, info, setPop, played],
  );

  const close = useCallback(() => setPop(null), [setPop]);
  const leave = useCallback(() => {
    setPop(null);
    controls.letGoAll();
    live.setPanel(false);
  }, [live, controls, setPop]);
  useEffect(() => {
    addEventListener('popstate', leave); // the browser's Back and Forward, and every step of our own
    return () => removeEventListener('popstate', leave);
  }, [leave]);
  const go = useCallback(
    (to: string) => {
      leave(); // also when it is this screen already
      setPath(to);
    },
    [leave, setPath],
  );
  // A question about the robot goes when the robot is no longer as it was.
  const asIs = [state?.status, state?.posture, state?.force, view.link, view.stop, refusal(state, 'clear_stop')].join();
  const [asked, setAsked] = useState<{ pop: Pop | null; asIs: string }>({ pop: null, asIs });
  if (asked.pop !== pop) setAsked({ pop, asIs });
  else if (pop?.ask && asked.asIs !== asIs) setPopNow(null);

  const confirm = useCallback<App['confirm']>(
    (near, { title, text, yes, danger }, act) =>
      setPop({
        near,
        ask: true,
        label: title,
        body: <Question title={title} text={text} yes={yes} danger={danger} close={close} act={act} />,
      }),
    [close, setPop],
  );
  const signOut = useCallback(() => {
    void api.logout().then(
      () => location.assign('/'),
      (error: unknown) => {
        const code = error instanceof Refused ? error.code : '';
        if (code === 'not_signed_in') location.assign('/');
        // signed out all the same, but only until the robot starts again
        else if (code === 'no_space') signedOut(said(error));
        else live.note(said(error));
      },
    );
  }, [live, signedOut]);

  // the first time this computer takes control it learns what leaving the page does
  useEffect(() => {
    if (!view.inControl || localStorage.getItem('told') === 'yes') return;
    localStorage.setItem('told', 'yes');
    live.note(KEEP_OPEN);
  }, [view.inControl, live]);
  // the screen stays awake while this browser is in control, and as long as the assistant may move the robot
  const awake = view.inControl || state?.permission !== undefined;
  useEffect(() => {
    if (!awake || !awakeOn() || !('wakeLock' in navigator)) return;
    const lock = navigator.wakeLock.request('screen').catch(() => undefined);
    return () => void lock.then((l) => l?.release());
  }, [awake]);

  useLayoutEffect(() => {
    const key = (e: KeyboardEvent) => {
      if (e.key !== 'Escape') return;
      const { view: now } = live;
      if (!played && controls.moving()) {
        live.stop();
        return;
      }
      controls.letGoAll(); // a button that is being held acts no more
      if (document.querySelector('#pop')) {
        setPop(null);
        return;
      }
      if (!played && (now.inControl || now.stop || lost(now))) live.stop();
      else if (location.pathname.startsWith('/robot/')) setPath('/robot'); // no servo is chosen any more
    };
    addEventListener('keydown', key);
    return () => removeEventListener('keydown', key);
  }, [live, controls, setPop, setPath, played]);

  const faultList = session.faults();
  const app: App = useMemo(
    () => ({
      ...session,
      controls,
      view,
      state,
      faultList,
      path,
      go,
      choices,
      choose,
      pop: setPop,
      confirm,
      signOut,
      off,
    }),
    [session, controls, view, state, faultList, path, go, choices, setPop, confirm, signOut, off],
  );
  const [, screen = '', part = ''] = path.split('/');
  const title =
    screen === 'settings' && isGroup(part)
      ? GROUPS[part]
      : screen === 'sensors' && part
        ? otherSensors(info).find((s) => s.name === part)?.title
        : entryOf(info, path)?.name;
  useEffect(() => {
    if (title) document.title = `${title} - ${titleOf(info.name)}`;
    return () => {
      document.title = titleOf(info.name);
    };
  }, [title, info]);
  return (
    <AppContext value={app}>
      {used ? (
        <Frame pop={pop} close={close}>
          {/* every other screen begins with a heading that everybody sees */}
          {path === '/' && <h1 className="sr">{title}</h1>}
          <Screen path={path} />
        </Frame>
      ) : (
        <Frame start pop={pop} close={close}>
          <FirstUse done={() => {
              localStorage.setItem(seenKey, 'yes');
              setUsed(true);
            }}
          />
        </Frame>
      )}
    </AppContext>
  ); // prettier-ignore
}

function Question({
  title,
  text,
  yes,
  danger,
  close,
  act,
}: {
  title: string;
  text: string;
  yes: string;
  danger?: boolean;
  close: () => void;
  act: () => void;
}) {
  const [opened] = useState(() => performance.now());
  return (
    <>
      <h2>{title}</h2>
      <p>{text}</p>
      <div className="two">
        <Button act={close}>Cancel</Button>
        <Button
          look={danger ? 'danger' : 'main'}
          act={() => {
            if (performance.now() - opened < 500) return; // a double click never drops the robot
            close();
            act();
          }}
        >
          {yes}
        </Button>
      </div>
    </>
  );
}
