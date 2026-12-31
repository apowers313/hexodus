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
} from '../robot/words.ts';
import { type App, ready, slow, useApp } from './app.ts';
import { Button, Hold, Open } from './buttons.tsx';
import { Sign } from './signs.tsx';
import { colorOf, Temp, temps } from './temp.tsx';

// ---------------------------------------------------------------- actions

export function StandButton() {
  const app = useApp();
  return (
    <Hold look="main" ask="Stand up" act={() => void app.live.stand()}>
      Hold to stand up
    </Hold>
  );
}
export function LieButton({ look }: { look?: string }) {
  const app = useApp();
  if (refusal(app.state, 'lie_down') !== undefined) return null;
  return (
    <Hold look={look} ask="Lie down" act={() => void app.live.lieDown()}>
      Hold to lie down
    </Hold>
  );
}
/** Turns off all motors, or those of one part. The robot itself asks for a second message. */
export function MotorsOffButton({
  children = 'Turn off motors...',
  joints,
  title,
  text,
}: {
  children?: string;
  joints?: string[];
  title?: string;
  text?: string;
}) {
  const app = useApp();
  const { state, live, confirm } = app;
  if (state?.status !== 'stopped' || isDown(state) || refusal(state, 'motors_off') !== undefined) return null;
  return (
    <Button look="danger" act={(el) =>
        void live.askMotorsOff(joints).then(({ ok, code }) => {
          if (!ok || !code) return;
          const all = { title: 'Turn off motors?', text: 'The robot will drop to the floor and the arm will fall. Use this only if something is caught.' };
          confirm(el, { title: title ?? all.title, text: text ?? all.text, yes: 'Turn off motors', red: true }, () => void live.motorsOff(code, joints));
        })
      }>
      {children}
    </Button>
  ); // prettier-ignore
}
function ClearButton({ look = 'main' }: { look?: string }) {
  const { state, live, view } = useApp();
  if (refusal(state, 'clear_stop') !== undefined && !view.clearing) return null;
  return (
    <Button
      look={look}
      busy={view.clearing !== ''}
      act={() => void live.clearStop(state?.last_stop?.reason === 'tilted' || view.clearFailed?.part !== undefined)}
    >
      {view.clearing || 'Clear stop'}
    </Button>
  );
}
/** The jaws hold something, or were closing when it was stopped: one press clears the stop and opens them, nothing else. */
function FreeButton() {
  const { controls } = useApp();
  if (!controls.freesHand()) return null;
  return (
    <button type="button" className="b" data-go="grip-open" aria-keyshortcuts="N">
      <kbd>N</kbd> <b>Clear stop and open gripper</b>
    </button>
  );
}
export const KEEP_OPEN = 'Keep this page open. The robot lies down if you leave it.';
export const TakeButton = ({ children = 'Take control', look = 'main' }: { children?: string; look?: string }) => {
  const { live } = useApp();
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
  /** the button on the line itself, while the details are closed */
  inline?: ReactNode;
  link?: string;
  more?: number;
  /** the sentence on the card of Home and Drive while the banner is closed */
  short?: string;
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
  const power = info.texts.supply_switch;
  const where = power ? <p><b>Where it is:</b> {power}</p> : null; // prettier-ignore
  if (view.stop === 'fail')
    return {
      key: 'fail', icon: 'warning', look: 'red', title: 'Robot may still be moving', fixed: true,
      body: view.guardSilent ? (
        <><p className="lead">The robot's safety program isn't responding. Turn off the power switch. The robot will drop.</p>{where}</>
      ) : (
        <>
          <p className="lead">It didn't respond to Stop. If it moves, turn off its power switch. The robot will drop.</p>
          {where}
          <p>Still trying to reach the robot.</p>
        </>
      ),
    }; // prettier-ignore
  if (view.stop)
    return {
      key: 'sending',
      icon: 'spin',
      look: 'dark',
      title: view.stop === 'wait' ? 'Still sending stop...' : 'Sending stop...',
    };
  if (lost(view))
    return {
      key: 'lost', icon: 'offline', look: 'strong', title: 'Connection lost',
      body: (
        <>
          <p>Reconnecting...</p>
          {state?.status === 'moving' && <p>It should stop by itself, but this page can't confirm it.</p>}
          <p>If the robot must stop now, turn off its power switch. The robot will drop.</p>
          {where}
        </>
      ),
      acts: <Button busy={view.link === 'trying'} act={() => app.live.retry()}>Retry</Button>,
    }; // prettier-ignore
  if (!state) return null;
  if (busyMoving(state)) return faultList[0]?.level === 'warning' ? faultBanner(faultList) : null;
  if (view.stopping) return { key: 'stopping', icon: 'spin', look: 'dark', title: 'Stopping...' };

  const failed = view.clearFailed && <p className="err">{view.clearFailed.text}</p>;
  // Who stopped it may close the details, go to another page or load this one again: the way on stays in sight. Where the
  // stop cannot be cleared yet, the sentence that says what to do does.
  const clears = refusal(state, 'clear_stop') === undefined;
  const inline = state.status === 'stopped' ? <ClearButton look="main inline" /> : undefined;
  const stuck = state.status === 'stopped' && !clears;
  const hot = isDown(state) && !stuck && state.cannot.stand === 'locked_hot' ? hottest(app, state) : undefined;
  if (hot?.joint.temperature) {
    const at = Math.round(hot.heat);
    const cool = hot.joint.temperature[1] - COOLER;
    const minutes = history.minutesTo(hot.joint.name, cool);
    const when = minutes
      ? `You can stand up again in about ${minutes} ${minutes === 1 ? 'minute' : 'minutes'}.`
      : 'You can stand up again when it has cooled.';
    return {
      key: 'hot', icon: 'warning', look: 'dark', title: `${hot.joint.title} overheated`, short: when, inline,
      body: (
        <>
          <p>The robot lay down to protect it. {when}</p>
          <label className="cool">
            <progress max={COOLER} value={Math.max(0, hot.joint.temperature[1] - at)} style={{ color: colorOf(at) }} />
            <span><Temp heat={at} />, ready at <Temp heat={cool} /></span>
          </label>
          {state.status === 'stopped' && <p>The robot is also stopped.</p>}
          {failed}
        </>
      ),
      acts: state.status === 'stopped' ? <ClearButton /> : undefined,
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
      fixed: lies || !clears, inline,
      key: `stop ${stop.title}`, icon: stop.red ? 'warning' : 'octagon', look: stop.red ? 'red' : 'dark', title: stop.title, time: at,
      body: (
        <>
          <p>{stop.body}</p>
          {heavy && <p>{temps(`${heavy.title}. ${heavy.more}`)}</p>}
          {failed}
        </>
      ),
      acts: lies ? (
        <>
          <LieButton look="main" />
          <MotorsOffButton />
        </>
      ) : (
        <>
          <ClearButton />
          <FreeButton />
          {stop.link && <Open to={stop.link.to}>{stop.link.label}</Open>}
          {!isDown(state) && state.cannot.clear_stop !== 'tilted' && <LieButton />}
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
      key: 'asked', icon: 'assistant', look: 'strong', title: 'Assistant wants to move the robot', fixed: true,
      body: (
        <>
          <p>
            It can stand up, walk and lie down. {asked.reason && <>Its reason: <span className="quote">'{asked.reason}'</span></>}
          </p>
          {alone !== undefined && <p>With nobody in control, the robot lies down in {alone} s.</p>}
        </>
      ),
      acts: (
        <>
          <Button act={() => app.live.notNow(asked.client)}>Not now</Button>
          <Button look="main" act={() => void app.live.allow(asked.client)}>Allow for 10 minutes</Button>
        </>
      ),
    }; // prettier-ignore
  if (alone !== undefined)
    return {
      key: 'countdown',
      icon: 'clock',
      look: 'strong',
      title: `Lying down in ${alone} s`,
      inline: (
        <TakeButton look="main inline">{state.posture === 'standing' ? 'Keep standing' : 'Take control'}</TakeButton>
      ),
    };
  return faultBanner(faultList);
}
function faultBanner([first, ...rest]: App['faultList']): Banner | null {
  if (!first) return null;
  return {
    key: first.key, icon: first.level, look: first.level === 'warning' ? 'red' : 'caution', title: temps(`${first.title}. ${first.more}`.trim()),
    link: rest.length ? '/faults' : first.link, more: rest.length,
  }; // prettier-ignore
}
export const isOpen = (app: App, banner: Banner | null) =>
  banner !== null && banner.body !== undefined && (banner.fixed === true || app.view.panel);

export function BannerLine({ banner, open }: { banner: Banner | null; open: boolean }) {
  const app = useApp();
  if (!banner) return null;
  const { icon, title, more, time } = banner;
  const inner = (
    <>
      <Sign name={icon} />
      <span className="mt">{title}</span>
      {more ? <span className="more" aria-label={`${more} more`}>{`+${more}`}</span> : null}
      {time && <time>{time}</time>}
    </>
  );
  return (
    <div className={`msg ${banner.look}`}>
      {banner.body !== undefined && !banner.fixed ? (
        <button
          type="button"
          className="msgmain"
          aria-expanded={open}
          aria-controls="panel"
          onClick={() => app.live.setPanel(!open)}
        >
          {inner}
          <i className={`chev ${open ? 'up' : 'down'}`} />
          <span className="sr">{open ? 'Hide' : 'Show'} details</span>
        </button>
      ) : banner.link && banner.link !== app.path ? (
        <button type="button" className="msgmain" onClick={() => app.go(banner.link ?? '/')}>
          {inner}
          <i className="chev" />
        </button>
      ) : (
        <div className="msgmain">{inner}</div>
      )}
      {!open && banner.inline}
    </div>
  );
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

const Card = ({ title, text, children }: { title?: ReactNode; text?: string; children?: ReactNode }) => (
  <section className="next">
    {title && <h2>{title}</h2>}
    {text && <p>{text}</p>}
    {children && <div className="two">{children}</div>}
  </section>
);
const until = (app: App) => {
  const end = app.state?.permission?.until;
  return end === undefined
    ? ''
    : ` until ${new Date(app.history.timeOf(end)).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', hour12: false })}`;
};
export function NextStep({ drive = false }: { drive?: boolean }) {
  const { view, info } = useApp();
  return (
    <>
      {view.left && (
        <Card
          text={`You left this page, so it gave up control. With nobody in control for ${info.lie_down_after} seconds, the robot lies down.`}
        />
      )}
      <Next drive={drive} />
    </>
  );
}
function Next({ drive }: { drive: boolean }) {
  const app = useApp();
  const { view, state, info, faultList } = app;
  const banner = bannerNow(app);
  if (blind(view) || !state || view.stop || view.stopping || isOpen(app, banner)) return null;
  const silent = faultList.find((f) => f.key === 'board_silent');
  if (silent) return <Card title={silent.title} text={silent.more}><Open to={silent.link}>{silent.view}</Open></Card>; // prettier-ignore
  if (bodyUnknown(view)) return null;
  if (busyMoving(state)) return <Card title={<><Sign name="spin" />{stateWords(view)[1]}</>} text={folding(state) ? 'Then it stands up.' : undefined} />; // prettier-ignore
  // the banner has the button, or says what to do first
  if (state.status === 'stopped') return app.controls.freesHand() ? <Card><FreeButton /></Card> : null; // prettier-ignore
  if (banner?.short) return <Card text={banner.short} />;
  const by = other(view);
  if (by)
    return (
      <Card
        title={`${by.name} is ${state.status === 'moving' ? 'driving' : `in control${by.kind === 'assistant' ? until(app) : ''}`}`}
      >
        <TakeButton />
      </Card>
    );
  if (state.cannot.stand === 'on_trial') return <Card title="Installing update" text="The robot can't move until it is done."><Open to="/settings/update">View update</Open></Card>; // prettier-ignore
  if (state.supply === 'off')
    return (
      <Card
        text={
          info.texts.supply_switch
            ? `Switch on the servo power: ${info.texts.supply_switch}.`
            : 'Switch on the servo power.'
        }
      />
    );
  // somebody moved the legs, or standing up was stopped halfway
  const foldsFirst = outOfPlace(state, info)
    ? 'Its legs or arm are out of place. It first raises and folds its arm and draws in its legs, then it stands up.'
    : undefined;
  if (isDown(state)) {
    const why = refusal(state, 'stand');
    if (why === 'settings_refused') return <Card><Open to="/settings/check">Open system check</Open></Card>; // prettier-ignore
    const failed = faultList.find((f) => f.key.startsWith('motor_off'));
    if (failed) return <Card><Open to={failed.link}>{failed.view}</Open></Card>; // prettier-ignore
    if (why === undefined) return <Card text={foldsFirst}><StandButton /></Card>; // prettier-ignore
    return <Card text={sentence({ error: why }, info)} />;
  }
  // standing up was stopped halfway
  if (state.posture !== 'standing')
    return <Card text={foldsFirst}>{refusal(state, 'stand') === undefined && <StandButton />}<LieButton /></Card>; // prettier-ignore
  if (refusal(state, 'joints') === 'outside_limits')
    return (
      <Card text="A joint is beyond its range, so the robot cannot drive yet. The arm folds, then it can. The robot stays up.">
        <Hold look="main" ask="Fold the arm" act={() => void app.live.stand()}>
          Hold to fold the arm
        </Hold>
        <LieButton />
      </Card>
    );
  const waits = !view.inControl && banner?.inline !== undefined;
  const text =
    !view.inControl && slow(view)
      ? `${slow(view)}. Move closer to the robot or your Wi-Fi router.`
      : waits
        ? 'Nobody is in control. Press "Keep standing", above, to take control.'
        : undefined;
  return (
    <Card text={text}>
      {!drive && ready(app) && (
        <Open to="/drive" look="main">
          Drive
        </Open>
      )}
      {!view.inControl && !waits && !drive && <TakeButton />}
      <LieButton />
    </Card>
  );
}
