// The one banner under the bar, its open part, and the card with the action that works now. All three read the same rules.
import { type ReactNode, useEffect, useState } from 'react';
import type { State } from '../contract/live.out.ts';
import {
  isDown,
  lost,
  other,
  type Sign as SignName,
  stopInfo,
  busyMoving,
  folding,
  outOfPlace,
  stateWords,
  blind,
  bodyUnknown,
  refusal,
  sentence,
  HELD,
  lower,
  noWalking,
  powerSwitch,
  switchOn,
  upper,
} from '../robot/words.ts';
import { type App, slow, useApp } from './app.ts';
import { Button, Open } from './buttons.tsx';
import { Posture } from './posture.tsx';
import { Facts } from './table.tsx';
import { Sign } from './signs.tsx';
import { FarEnd } from './table.tsx';
import { temps } from './temp.tsx';

// ---------------------------------------------------------------- actions

/** Stands up or lies down, where it can. On Home it stands in the row, in every state. */
export function PostureButton() {
  const app = useApp();
  const { state, path } = app;
  const no = (action: 'stand' | 'lie_down') => refusal(state, action) !== undefined;
  if (path === '/' || !state || app.info.replay) return null;
  const stands = state.posture === 'standing' || state.status === 'stopped'; // a stopped robot can only lie down
  if (isDown(state) ? no('stand') : no('lie_down') && (stands || no('stand'))) return null;
  return <Posture />;
}
/** Turns off all motors, or those of one part. The robot itself asks for a second message. */
export function MotorsOffButton({
  children = 'Turn off motors...',
  joints,
  title,
  text,
  stays,
}: {
  children?: string;
  joints?: string[];
  title?: string;
  text?: string;
  /** it is there at every time, and dimmed while it cannot be used */
  stays?: boolean;
}) {
  const app = useApp();
  const { state, live, confirm } = app;
  const why = state && isDown(state) ? 'Motors are off already' : state?.status !== 'stopped' || refusal(state, 'motors_off') !== undefined ? 'Stop the robot first' : ''; // prettier-ignore
  if (app.info.replay || (why && !stays)) return null;
  return (
    <FarEnd><Button look="danger tall" why={why} act={(el) =>
        void live.askMotorsOff(joints).then(({ ok, code }) => {
          if (!ok || !code) return;
          const all = { title: 'Turn off motors?', text: 'The robot will drop to the floor and the arm will fall. Use this only if something is caught.' };
          confirm(el, { title: title ?? all.title, text: text ?? all.text, yes: 'Turn off motors', danger: true }, () => void live.motorsOff(code, joints));
        })
      }>
      {children}
    </Button></FarEnd>
  ); // prettier-ignore
}
/** Stays while the robot is stopped: what it cannot do now it says. In the first second of a stop a nervous second click does nothing. */
function ClearButton({ look = 'act' }: { look?: string }) {
  const { state, live, view, info } = useApp();
  const [fresh, setFresh] = useState(true);
  useEffect(() => {
    const timer = setTimeout(() => setFresh(false), 1000);
    return () => clearTimeout(timer);
  }, []);
  const why = view.clearing ? undefined : refusal(state, 'clear_stop');
  if (info.replay) return null;
  return (
    <Button
      look={look}
      rests={fresh}
      busy={view.clearing !== ''}
      why={why && sentence({ error: why }, info)}
      act={() => void live.clearStop(state?.last_stop?.reason === 'tilted' || view.clearFailed?.part !== undefined)}
    >
      {view.clearing || 'Clear stop'}
    </Button>
  );
}
/** The jaws hold something, or were closing when it was stopped: one press clears the stop and opens them, nothing else. */
function FreeButton() {
  const { controls, info } = useApp();
  if (info.replay || !controls.freesHand()) return null;
  return (
    <button type="button" className="b" data-go="grip-open" aria-keyshortcuts="N">
      <kbd>N</kbd> <b>Clear stop and open gripper</b>
    </button>
  );
}
export const KEEP_OPEN = 'Keep this tab open. The robot lies down if you leave.';
export const TakeButton = ({ children = 'Take control', look = 'main' }: { children?: string; look?: string }) => {
  const { live, info } = useApp();
  if (info.replay) return null;
  return (
    <Button look={look} act={() => void live.take()}>
      {children}
    </Button>
  );
};

// ---------------------------------------------------------------- what is going on

interface Banner {
  /** another cause has another key: the buttons are dead for half a second after it opens */
  key: string;
  icon: SignName;
  look: string;
  title: ReactNode;
  time?: string;
  body?: ReactNode;
  acts?: ReactNode;
  /** open and without a way to close it */
  fixed?: boolean;
  /** the way out, at the left end of the line, far from STOP */
  act?: ReactNode;
  /** the key of the fault that the line tells: a press on it opens it under Logs */
  fault?: string;
  /** the sentence on the card of Home while the banner is closed */
  short?: ReactNode;
  /** on Home its open part stands on the card, over the rows, and the picture stays free */
  card?: boolean;
}
const clock = (at: number) => new Date(at).toLocaleTimeString([], { hour12: false });

function hottest(app: App, state: State) {
  const list = app.info.joints.flatMap((joint, i) => {
    const heat = state.temperature[i];
    return joint.temperature && typeof heat === 'number' ? [{ joint, heat, over: heat - joint.temperature[1] }] : [];
  });
  return list.sort((a, b) => b.over - a.over)[0];
}
/** The lock ends when every servo is this much below the temperature at which the robot lies down. */
const COOLER = 15;

export function bannerNow(app: App): Banner | null {
  const { view, state, info, faultList, history } = app;
  const off = powerSwitch(info);
  const retry = <Button look="act" act={() => app.live.retry()}>Retry</Button>; // prettier-ignore
  if (view.stop === 'fail')
    return {
      key: 'fail', icon: 'warning', look: 'red', title: 'Robot may still be moving', fixed: true,
      body: view.guardSilent ? (
        <p className="lead">The robot's safety program isn't responding. Turn off {off}. The robot will drop.</p>
      ) : (
        <>
          <p className="lead">No response to STOP. If the robot moves, turn off {off}. The robot will drop.</p>
          <p>Still trying to reach the robot.</p>
        </>
      ),
      card: true, act: retry,
    }; // prettier-ignore
  if (view.stop)
    return {
      key: 'sending',
      icon: 'spin',
      look: 'dark',
      title: view.stop === 'wait' ? 'Still sending stop...' : 'Sending stop...',
    };
  if (lost(view) && view.full) return { key: 'full', icon: 'offline', look: 'red', title: view.full, act: retry };
  if (lost(view))
    return {
      key: 'lost', icon: 'offline', look: 'red', title: `Connection lost ${app.live.silence} s ago. Reconnecting...`,
      body: (
        <>
          <p>The robot stops 0.5 s after the last command and lies down after {info.lie_down_after} s. That can't be confirmed from here.</p>
          <p>If it must stop now, turn off {off}. The robot will drop.</p>
        </>
      ),
      card: true, act: retry,
    }; // prettier-ignore
  if (!state) return null;
  if (busyMoving(state)) return faultList[0]?.level === 'warning' ? faultBanner(faultList) : null;
  if (view.stopping) return { key: 'stopping', icon: 'spin', look: 'dark', title: 'Stopping...' };

  const failed = view.clearFailed && <p className="err">{view.clearFailed.text}</p>;
  // whatever the line tells, on every screen and after the page was loaded anew
  const act = state.status === 'stopped' ? <ClearButton /> : undefined;
  const stuck = act && refusal(state, 'clear_stop') !== undefined;
  const hot = isDown(state) && !stuck && state.cannot.stand === 'locked_hot' ? hottest(app, state) : undefined;
  if (hot?.joint.temperature) {
    const at = Math.round(hot.heat);
    const cool = hot.joint.temperature[1] - COOLER;
    const minutes = history.minutesTo(hot.joint.name, cool);
    const when = temps(
      `The robot lay down to cool. Ready when the ${lower(hot.joint.title)} is at ${cool} C${minutes ? `, in about ${minutes} min` : ''}.`,
      hot.joint.temperature[1],
    );
    return {
      key: 'hot', icon: 'warning', look: 'red', title: temps(`${hot.joint.title} overheated, ${at} C`, hot.joint.temperature[1]), short: when, act,
      fault: faultList.find((f) => f.parts.includes(hot.joint.name))?.key,
      body: (
        <>
          <p>{when}{act && ' It is also stopped.'}</p>
          {failed}
        </>
      ),
    }; // prettier-ignore
  }
  const stop = stopInfo(view, info, faultList);
  if (stop) {
    // while it is stopped, nothing else on the screen says that it should lie down
    const heavy = faultList.find((f) => /^(servo_hot|battery_empty)/.test(f.key));
    const at =
      state.last_stop && state.last_stop.reason !== 'restarted'
        ? clock(history.timeOf(state.last_stop.now))
        : undefined;
    const lies = stop.lieDownFirst && refusal(state, 'lie_down') === undefined;
    return {
      act,
      key: `stop ${stop.title}`, icon: 'warning', look: 'red', title: stop.title, time: at,
      body: (
        <>
          <p>{stop.body}</p>
          {heavy && <p>{temps(`${heavy.title}. ${heavy.more}`, heavy.limit)}</p>}
          {failed}
        </>
      ),
      acts: lies ? (
        <>
          <PostureButton />
          <MotorsOffButton />
        </>
      ) : (
        <>
          <FreeButton />
          {stop.link && <Open to={stop.link.to}>{stop.link.label}</Open>}
          {!isDown(state) && state.cannot.clear_stop !== 'tilted' && <PostureButton />}
          {state.cannot.clear_stop !== 'tilted' && <MotorsOffButton />}
        </>
      ),
    }; // prettier-ignore
  }
  if (isDown(state) && state.cannot.stand === 'locked_battery')
    return {
      key: 'battery', icon: 'warning', look: 'red', title: 'Charge the battery', short: 'You can stand up again when the battery is charged.',
      body: <p>The robot lay down to protect it. You can stand up again at {info.battery?.unlock ?? '?'} V. Do not charge a pack that reads below 9 V.</p>,
    }; // prettier-ignore
  const alone = state.lie_down_in !== undefined && !state.holder ? Math.ceil(state.lie_down_in) : undefined;
  const asked = view.asked;
  if (asked && !view.motion)
    return {
      key: 'asked', icon: 'assistant', look: 'dark', title: 'Assistant wants to move the robot', fixed: true,
      body: (
        <>
          <p>
            It can stand up, walk and lie down. {asked.reason && <>Reason: <span className="quote">"{asked.reason}"</span>. </>}
            While the assistant drives, this browser is not in control. STOP always works.
          </p>
          {alone !== undefined && <p>With nobody in control, the robot lies down in {alone} s.</p>}
        </>
      ),
      acts: (
        <>
          <Button look="main" act={() => void app.live.allow(asked.client)}>Allow for 10 min</Button>
          <Button act={() => app.live.notNow(asked.client)}>Not now</Button>
        </>
      ),
    }; // prettier-ignore
  if (alone !== undefined)
    return {
      key: 'countdown',
      icon: 'clock',
      look: 'dark',
      title: `Lying down in ${alone} s`,
      act: <TakeButton look="act">{state.posture === 'standing' ? 'Keep standing' : 'Take control'}</TakeButton>,
    };
  return faultBanner(faultList);
}
/** Its name, and the number that matters: "Left front knee overheated, 81 C". */
function faultLine({ title, facts }: App['faultList'][0]) {
  const heat = facts.find(([name]) => name === 'Temperature')?.[1];
  return heat ? `${title.replace(` (${heat})`, '')}, ${heat}` : title;
}
function faultBanner([first, ...rest]: App['faultList']): Banner | null {
  if (!first) return null;
  return {
    key: first.key, fault: first.key, icon: first.level, look: first.level === 'warning' ? 'red' : 'caution', title: temps(faultLine(first), first.limit),
    body: (
      <>
        {first.more && <p>{temps(first.more, first.limit)}</p>}
        <Facts list={first.facts.map(([name, value]) => [name, temps(value, first.limit)] as const)} />
        {rest.length > 0 && <Facts list={rest.map((f) => [upper(f.level), temps(faultLine(f), f.limit)] as const)} />}
      </>
    ),
    acts: <Open to={first.link}>{first.view}</Open>,
  }; // prettier-ignore
}
export const isOpen = (app: App, banner: Banner | null) =>
  banner !== null &&
  banner.body !== undefined &&
  !(banner.card && app.path === '/') &&
  (banner.fixed === true || app.view.panel);

export function BannerLine({ banner, open }: { banner: Banner | null; open: boolean }) {
  const { live, choose, go, path } = useApp();
  if (!banner) return null;
  const { icon, title, time, fault } = banner;
  const inner = (
    <>
      <Sign name={icon} />
      <span>
        {title}
        {time && (
          <span className="when">
            , <time>{time}</time>
          </span>
        )}
      </span>
    </>
  );
  return (
    <div className={`msg ${banner.look}`}>
      {banner.act}
      {fault ? (
        <button
          type="button"
          className="msgmain"
          onClick={() => {
            choose({ fault });
            go('/logs/active');
          }}
        >
          {inner}
        </button>
      ) : (
        <div className="msgmain">{inner}</div>
      )}
      {banner.body !== undefined && !banner.fixed && !(banner.card && path === '/') && (
        <button type="button" className="b det" aria-expanded={open} aria-controls="panel" onClick={() => live.setPanel(!open)}>
          <b>Details</b>
          <i className={`chev ${open ? 'up' : 'down'}`} />
        </button>
      )}
    </div>
  ); // prettier-ignore
}
/** The open part. Its buttons do nothing for half a second, so that a nervous second click does nothing. */
export function BannerPanel({ banner }: { banner: Banner }) {
  const [fresh, setFresh] = useState(true);
  useEffect(() => {
    const timer = setTimeout(() => setFresh(false), 500);
    return () => clearTimeout(timer);
  }, []);
  const still = (e: React.SyntheticEvent) => {
    if (!fresh) return;
    e.preventDefault();
    e.stopPropagation();
  };
  return (
    <section className="panel" id="panel" aria-label="Details" onClickCapture={still} onPointerDownCapture={still}>
      <div className="p-text">{banner.body}</div>
      {banner.acts && <div className="p-acts">{banner.acts}</div>}
    </section>
  );
}

// ---------------------------------------------------------------- the card: the one action that works now

/** `must`: its text stands nowhere else, so it stays in a window that is too short, and scrolls. */
const Card = ({ title, text, must, children }: { title?: ReactNode; text?: ReactNode; must?: boolean; children?: ReactNode }) => (
  <section className={`next ${must ? 'must' : ''}`}>
    {title && <h2>{title}</h2>}
    {text && <div className="says">{text}</div>}
    {children && <div className="two">{children}</div>}
  </section>
); // prettier-ignore
const until = (app: App) => {
  const end = app.state?.permission?.until;
  return end === undefined
    ? ''
    : ` until ${new Date(app.history.timeOf(end)).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', hour12: false })}`;
};
export function NextStep() {
  const { view, info } = useApp();
  if (info.replay) return null; // no action works there
  return (
    <>
      {view.left && (
        <Card
          text={`Control was released when you left this tab. With nobody in control for ${info.lie_down_after} s, the robot lies down.`}
        />
      )}
      <Next />
    </>
  );
}
function Next() {
  const app = useApp();
  const { view, state, info, faultList } = app;
  const banner = bannerNow(app);
  const open = isOpen(app, banner);
  if (banner?.card && !open) return <Card must text={banner.body}><Button look="again main" act={() => app.live.retry()}>Retry</Button></Card>; // prettier-ignore
  if (blind(view) || !state || view.stop || view.stopping) return null;
  if (open && (banner?.short || !banner?.fault)) return null; // the details say it, and have its buttons
  const silent = faultList.find((f) => f.key === 'board_silent');
  if (silent) return <Card title={silent.title} text={silent.more}><Open to={silent.link}>{silent.view}</Open></Card>; // prettier-ignore
  if (bodyUnknown(view)) return null;
  if (busyMoving(state)) return <Card title={<><Sign name="spin" />{stateWords(view)[1]}</>} text={folding(state) ? 'Then it stands up.' : undefined} />; // prettier-ignore
  if (state.status === 'stopped')
    return (
      <Card text={isDown(state) ? undefined : HELD}>
        {refusal(state, 'clear_stop') === undefined && <ClearButton look="again main" />}
        <FreeButton />
        {state.cannot.clear_stop !== 'tilted' && <MotorsOffButton />}
      </Card>
    );
  const hot = banner?.key === 'hot' && faultList[0];
  if (banner?.short) return <Card text={banner.short}>{hot && <Open to={hot.link}>{hot.view}</Open>}</Card>;
  const by = other(view);
  if (by)
    return (
      <Card text={`${by.name} is in control${by.kind === 'assistant' ? until(app) : ''}.`}>
        <TakeButton />
      </Card>
    );
  if (state.cannot.stand === 'on_trial') return <Card title="Installing update" text="The robot can't move until it finishes."><Open to="/settings/system">Open System</Open></Card>; // prettier-ignore
  if (state.supply === 'off') return <Card text={switchOn(info)} />;
  // somebody moved the legs, or standing up was stopped halfway
  const foldsFirst = outOfPlace(state, info)
    ? 'Legs or arm out of place. The robot will fold its arm and draw in its legs, then stand up.'
    : undefined;
  if (isDown(state)) {
    const why = refusal(state, 'stand');
    if (why === 'settings_refused') return <Card><Open to="/settings/robot">Open Settings</Open></Card>; // prettier-ignore
    const failed = faultList.find((f) => f.key.startsWith('motor_off'));
    if (failed) return <Card><Open to={failed.link}>{failed.view}</Open></Card>; // prettier-ignore
    if (why === undefined && !view.inControl && !foldsFirst)
      return (
        <Card>
          <TakeButton />
        </Card>
      );
    if (why === undefined) return foldsFirst ? <Card text={foldsFirst} /> : null;
    return <Card text={sentence({ error: why }, info)} />;
  }
  // standing up was stopped halfway
  if (state.posture !== 'standing') return foldsFirst ? <Card text={foldsFirst} /> : null;
  if (view.inControl) {
    const no = noWalking(state, info);
    return no ? <Card text={temps(no, faultList.find((f) => f.key.startsWith('servo_warm'))?.limit)} /> : null; // the controls are there
  }
  const waits = banner?.act !== undefined;
  const text = slow(view)
    ? `${slow(view)}. Move closer to the robot or your Wi-Fi router.`
    : waits
      ? 'Nobody is in control. Press Keep standing to take control.'
      : undefined;
  return <Card text={text}>{!waits && <TakeButton />}</Card>;
}
