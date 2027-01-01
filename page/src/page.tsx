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
import { Camera } from './screens/camera.tsx';
import { ComputerScreen } from './screens/computer.tsx';
import { Drive } from './screens/drive.tsx';
import { Home } from './screens/home.tsx';
import { Legs } from './screens/legs.tsx';
import { Lidar } from './screens/lidar.tsx';
import { Limb } from './screens/limb.tsx';
import { Faults, Log } from './screens/lists.tsx';
import { Media } from './screens/media.tsx';
import { SensorScreen } from './screens/sensor.tsx';
import { Sensors } from './screens/sensors.tsx';
import { Settings, TABS } from './screens/settings.tsx';
import { SetupClosed, SetUp } from './screens/set-up.tsx';
import { FirstUse, SignIn } from './screens/sign-in.tsx';
import { type App, AppContext, type Choices, type Pop, useApp } from './ui/app.ts';
import { Button, Open } from './ui/buttons.tsx';
import { KEEP_OPEN } from './ui/banner.tsx';
import { Controls } from './ui/controls.ts';
import { entryName, Frame, PopOver } from './ui/frame.tsx';
import { shortcuts } from './ui/groups.tsx';
import { listen } from './ui/press.ts';
import { cameraOf, scannerOf } from './ui/pictures.tsx';
import { play } from './ui/sound.ts';

const titleOf = (robot: string) => `${robot} - Hexodus`;

export function Page() {
  const [session, setSession] = useState<Session>();
  const [robot, setRobot] = useState('');
  const [phase, setPhase] = useState<'asking' | 'sign-in' | 'in' | NonNullable<SessionInfo['setup']>>('asking');
  const [note, setNote] = useState('');
  const [trouble, setTrouble] = useState('');
  const current = useRef<Session>(undefined);
  const entering = useRef(false);

  const enter = useCallback(async () => {
    if (entering.current || current.current) return; // one session: a slow robot answers every question in the end
    entering.current = true;
    const leave = () => {
      current.current?.end();
      current.current = undefined;
      setSession(undefined);
      setPhase('sign-in');
    };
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
    } catch (error) {
      setTrouble(
        error instanceof Refused && error.code !== 'no_answer'
          ? error.message
          : "The robot doesn't answer. Trying again...",
      );
    } finally {
      entering.current = false;
    }
  }, []);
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
  if (phase === 'code' || phase === 'own_wifi') return <SetUp key={phase} robot={robot} way={phase} enter={again} />;
  if (phase === 'closed') return <SetupClosed robot={robot} enter={again} />;
  if (phase === 'sign-in') return <SignIn robot={robot} enter={() => void enter()} note={note} />;
  if (phase === 'in' && session) return <Inside session={session} />;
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
    // choosing another servo or picture is no step: Back leaves the screen, and does not go through all that were looked at
    const screen = /^\/(?:legs|arm|media)(?=\/)/.exec(to)?.[0];
    if (screen && location.pathname.startsWith(screen)) history.replaceState(null, '', to);
    else history.pushState(null, '', to);
    dispatchEvent(new PopStateEvent('popstate'));
  }, []);
  return [path, go];
}
const SCREENS = ['', 'drive', 'camera', 'arm', 'limb', 'legs', 'lidar', 'sensors', 'media', 'faults', 'log', 'settings', 'computer']; // prettier-ignore
function Screen({ path }: { path: string }) {
  const { info } = useApp();
  const [, screen = '', rest = ''] = path.split('/');
  // an address from another robot may name what this one lacks
  const lacks =
    screen === 'drive' && !info.actions.includes('walk')
      ? 'This robot does not walk'
      : (screen === 'arm' || screen === 'limb') && !info.joints.some((j) => j.direct)
        ? 'This robot has no arm'
        : screen === 'camera' && !cameraOf(info)
          ? 'This robot has no camera'
          : screen === 'lidar' && !scannerOf(info)
            ? 'This robot has no lidar'
            : ['legs', 'arm', 'limb'].includes(screen) && rest && !jointOf(info, rest)
              ? 'This robot has no such servo'
              : !SCREENS.includes(screen) || (screen === 'settings' && !TABS.some(([tab]) => tab === rest))
                ? 'This robot has no such page'
                : '';
  if (lacks)
    return (
      <div className="noscan">
        <p>{lacks}</p>
        <Open to="/">Home</Open>
      </div>
    );
  switch (screen) {
    case 'drive':
      return <Drive />;
    case 'camera':
      return <Camera />;
    case 'arm':
    case 'limb': // as the address was called before
      return <Limb joint={rest} />;
    case 'legs':
      return <Legs joint={rest} />;
    case 'lidar':
      return <Lidar />;
    case 'sensors':
      return rest ? <SensorScreen key={rest} name={rest} /> : <Sensors />;
    case 'media':
      return <Media name={rest} />;
    case 'faults':
      return <Faults />;
    case 'log':
      return <Log />;
    case 'settings':
      return <Settings tab={rest} />;
    case 'computer':
      return <ComputerScreen />;
    default:
      return <Home />;
  }
}

function Inside({ session }: { session: Session }) {
  const { live, info } = session;
  const view = useSyncExternalStore(live.subscribe, live.get);
  const [path, setPath] = usePath();
  const [choices, choose] = useReducer((old: Choices, change: Partial<Choices>) => ({ ...old, ...change }), {
    home: 'parts',
  });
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
      setPopNow(next);
    },
    [controls],
  );
  // before the page is seen: from then on every key counts, Esc above all
  useLayoutEffect(() => listen(controls, info, () => setPop(shortcuts(info))), [controls, info, setPop]);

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
    (near, { title, text, yes, red }, act) =>
      setPop({
        near,
        ask: true,
        label: title,
        body: <Question title={title} text={text} yes={yes} red={red} close={close} act={act} />,
      }),
    [close, setPop],
  );
  const signOut = useCallback(() => {
    void api.logout().finally(() => location.assign('/'));
  }, []);

  // the first time this computer takes control it learns what leaving the page does
  useEffect(() => {
    if (!view.inControl || localStorage.getItem('told') === 'yes') return;
    localStorage.setItem('told', 'yes');
    live.note(KEEP_OPEN);
  }, [view.inControl, live]);
  // the screen stays awake while this browser is in control, and as long as the assistant may move the robot
  const awake = view.inControl || state?.permission !== undefined;
  useEffect(() => {
    if (!awake || !('wakeLock' in navigator)) return;
    const lock = navigator.wakeLock.request('screen').catch(() => undefined);
    return () => void lock.then((l) => l?.release());
  }, [awake]);

  useLayoutEffect(() => {
    const key = (e: KeyboardEvent) => {
      if (e.key !== 'Escape') return;
      const { view: now } = live;
      if (controls.moving()) {
        live.stop();
        return;
      }
      controls.letGoAll(); // a button that is being held acts no more
      if (document.querySelector('#pop')) {
        setPop(null);
        return;
      }
      if (now.inControl || now.stop || lost(now)) live.stop();
    };
    addEventListener('keydown', key);
    return () => removeEventListener('keydown', key);
  }, [live, controls, setPop]);

  const faultList = session.faults();
  const app: App = useMemo(
    () => ({ ...session, controls, view, state, faultList, path, go, choices, choose, pop: setPop, confirm, signOut }),
    [session, controls, view, state, faultList, path, go, choices, setPop, confirm, signOut],
  );
  const known = path === '/settings' ? '/settings/check' : path;
  const [, screen = '', part = ''] = known.split('/');
  const title =
    screen === 'settings'
      ? TABS.find(([tab]) => tab === part)?.[1]
      : screen === 'computer'
        ? 'Computer'
        : entryName(app, known);
  useEffect(() => {
    if (title) document.title = `${title} - ${titleOf(info.name)}`;
    return () => {
      document.title = titleOf(info.name);
    };
  }, [title, info]);
  // these begin with a heading that everybody sees; the others are known by their place in the navigation
  const headed = ['settings', 'computer'].includes(screen) || (screen === 'sensors' && part);
  return (
    <AppContext value={app}>
      {used ? (
        <Frame>
          {title && !headed && <h1 className="sr">{title}</h1>}
          <Screen path={known} />
        </Frame>
      ) : (
        <Frame start>
          <FirstUse done={() => {
              localStorage.setItem(seenKey, 'yes');
              setUsed(true);
            }}
          />
        </Frame>
      )}
      {pop && <PopOver key={pop.label} pop={pop} close={close} />}
    </AppContext>
  ); // prettier-ignore
}

function Question({
  title,
  text,
  yes,
  red,
  close,
  act,
}: {
  title: string;
  text: string;
  yes: string;
  red?: boolean;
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
          look={red ? 'red' : 'main'}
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
