// The three groups of controls, for walking, the body and the arm, and what belongs to them. The buttons carry only their
// mark: press.ts finds them by it, for the mouse and for their key.
import { type ReactNode, useEffect, useSyncExternalStore } from 'react';
import type { Path } from '../robot/live.ts';
import { looksAside } from '../robot/hand.ts';
import { floorInView, lookDown, measured, poseNow, poseTitle } from '../robot/moves.ts';
import type { RobotInfo } from '../contract/http.ts';
import { bodyUnknown, deg } from '../robot/words.ts';
import { type Action, ready, slow, useApp } from './app.ts';
import { LieButton } from './banner.tsx';
import { Seg, Switch } from './buttons.tsx';
import { ACTS, digitOf, GOES, goPose, isWalk, pathOf, SHARE, type Speed } from './controls.ts';
import { ActSign } from './signs.tsx';

export function useControls() {
  const { controls } = useApp();
  return [controls, useSyncExternalStore(controls.subscribe, controls.get)] as const;
}
const ARROWS: Record<string, string> = { ArrowUp: 'Up', ArrowDown: 'Down', ArrowLeft: 'Left', ArrowRight: 'Right' };
const Key = ({ name }: { name: string }) =>
  ARROWS[name] ? (
    <kbd aria-label={ARROWS[name]}>
      <svg viewBox="0 0 12 12" aria-hidden="true">
        <path
          d="M6 10.5V2M2.5 5.5L6 2l3.5 3.5"
          transform={`rotate(${{ Up: 0, Right: 90, Down: 180, Left: 270 }[ARROWS[name]] ?? 0} 6 6)`}
        />
      </svg>
    </kbd>
  ) : (
    <kbd>{name.toUpperCase()}</kbd>
  );

/** Moves while it is pressed, by the mouse or by its key. */
export function Act({ id, word, children }: { id: string; word?: string; children?: ReactNode }) {
  const app = useApp();
  const [controls, shown] = useControls();
  const act = controls.act(id);
  if (!act) return null;
  const on = shown.on.includes(id);
  const can = ready(app, actionOf(id)) && !slow(app.view);
  const off = !on && (!can || controls.why(id) !== '');
  const key = act.key.length > 1 ? act.key : act.key.toUpperCase();
  return (
    <button
      type="button"
      className={`mv ${on ? 'pressed' : ''} ${off ? 'off' : ''}`}
      aria-label={act.name}
      title={act.name}
      aria-keyshortcuts={key || undefined}
      aria-disabled={off || undefined}
      data-act={id}
    >
      {act.key && <Key name={act.key} />}
      {children ?? <ActSign id={id} />}
      {word && <small>{word}</small>}
    </button>
  );
}
const actionOf = (id: string): Action => (isWalk(id) ? 'walk' : id.startsWith('body') ? 'pose' : 'joints');

/** Goes to its end by itself after one press; while it does, the same button cancels it. */
export function Go({ id, name, keyName, here }: { id: string; name: string; keyName: string; here?: boolean }) {
  const app = useApp();
  const [controls, shown] = useControls();
  const on = shown.on.includes(id);
  const can = ready(app, actionOf(id)) && !slow(app.view);
  const off = !on && (!can || (!id.startsWith('go-') && controls.why(id) !== ''));
  return (
    <button
      type="button"
      className={`b go ${on ? 'going' : ''} ${here && !on ? 'here' : ''} ${off ? 'off' : ''}`}
      aria-label={on ? `${name}: cancel` : name}
      aria-keyshortcuts={keyName ? keyName.toUpperCase() : undefined}
      aria-disabled={off || undefined}
      aria-current={here && !on ? 'true' : undefined}
      data-go={id}
    >
      {keyName && <Key name={keyName} />}
      <b>{on ? 'Cancel' : name}</b>
    </button>
  );
}
function Group({ name, value, children }: { name: string; value: ReactNode; children: ReactNode }) {
  return (
    <section className="group" aria-label={name}>
      <h2>
        {name} <span>{value}</span>
      </h2>
      {children}
    </section>
  );
}

export function WalkGroup() {
  const { info } = useApp();
  const [controls, { run, steps, speed }] = useControls();
  const top = info.max_speed?.[0] ?? 0;
  return (
    <Group name="Walk" value={`${Number((SHARE[speed] * top).toFixed(3))} m/s`}>
      <div className="g3">
        {['turn-left', 'forward', 'turn-right', 'left', 'back', 'right'].map((way) => (
          <Act key={way} id={`walk-${way}`} />
        ))}
      </div>
      {run ? (
        <div className="runbox">
          <span>
            Step {run.step} of {run.steps}
          </span>
          <button type="button" className="b cancel" onClick={() => { controls.cancelRun(); }}>
            <b>Cancel</b>
          </button>
        </div>
      ) : (
        <div className="lbl">
          Click ={' '}
          <Seg label="Steps" now={steps} choose={(n) => { controls.choose({ steps: n }); }} list={[1, 3, 10].map((n) => ({ value: n, text: String(n) }))} />
          {steps > 1 ? 'steps' : 'step'}
        </div>
      )}
    </Group>
  ); // prettier-ignore
}

export function BodyGroup() {
  const { info, view } = useApp();
  const [controls] = useControls();
  const { height, roll, pitch } = info.pose_limits;
  const at = bodyUnknown(view) ? undefined : controls.bodyNow();
  const lean = at && [
    deg(at.pitch) && `${Math.abs(deg(at.pitch))} deg ${at.pitch > 0 ? 'forward' : 'back'}`,
    deg(at.roll) && `${Math.abs(deg(at.roll))} deg ${at.roll > 0 ? 'right' : 'left'}`,
  ];
  return (
    <Group name="Body" value={at ? `${Math.round(at.height * 1000)} mm, ${lean?.filter(Boolean).join(', ') || 'level'}` : 'No data'}>
      <div className="g4">
        {height ? <Act id="body-up" word="raise" /> : <i />}
        <i />
        {pitch ? <Act id="body-forward" word="tilt front" /> : <i />}
        <i />
        {height ? <Act id="body-down" word="lower" /> : <i />}
        {roll ? <Act id="body-left" word="tilt left" /> : <i />}
        {pitch ? <Act id="body-back" word="tilt back" /> : <i />}
        {roll && <Act id="body-right" word="tilt right" />}
      </div>
      {(roll ?? pitch) && (
        <div className="goes">
          <Go id="body-level" name="Level" keyName={GOES['body-level'] ?? ''} />
        </div>
      )}
    </Group>
  ); // prettier-ignore
}

/** `point`: a position that the pointer is on, to be drawn before anybody goes there. */
export function ArmGroup({ point }: { point: (pose: string) => void }) {
  const { info, state, view } = useApp();
  const [controls, shown] = useControls();
  const grip = info.joints.find((j) => j.direct && j.opening);
  const [closed, open] = grip?.opening ?? [0, 1];
  const at = grip && controls.armNow()?.[grip.name];
  const holds = state?.gripped;
  const here = poseNow(info, state);
  const value =
    bodyUnknown(view) || at === undefined
      ? ''
      : holds
        ? 'Holds something. N opens it'
        : shown.on.includes('grip-close')
          ? 'Closing. N opens it'
          : `Gripper ${Math.round((100 * (at - closed)) / (open - closed))}% open`;
  const opens = grip && <Go id="grip-open" name="Open" keyName="n" />;
  const closes = grip && <Go id="grip-close" name="Close" keyName="m" />;
  return (
    <Group name={info.sensors.some((s) => s.kinds.includes('color')) ? 'Arm and camera' : 'Arm'} value={value}>
      {controls.hand ? (
        <div className="g6">
          <Act id="arm-tilt-up" word="tilt up" />
          <Act id="arm-up" word="up" />
          <Act id="arm-roll-left" word="wrist left" />
          <Act id="arm-out" word="out" />
          <Act id="arm-roll-right" word="wrist right" />
          {opens}
          <Act id="arm-tilt-down" word="tilt down" />
          <Act id="arm-down" word="down" />
          <Act id="arm-left" word="left" />
          <Act id="arm-in" word="in" />
          <Act id="arm-right" word="right" />
          {closes}
        </div>
      ) : (
        <div className="goes">
          {opens}
          {closes}
        </div>
      )}
      <div className="goes">
        {Object.keys(info.poses).map((pose) => (
          <span key={pose} onPointerEnter={() => { point(pose); }} onPointerLeave={() => { point(''); }}
            onFocus={() => { point(pose); }} onBlur={() => { point(''); }}>
            <Go id={goPose(pose)} name={poseTitle(info, pose)} keyName={digitOf(info, pose)} here={here === pose} />
          </span>
        ))}
      </div>
    </Group>
  ); // prettier-ignore
}

/** Speed and keys: they hold for all three groups. */
export function Strip() {
  const app = useApp();
  const [controls, { speed, keys, focus }] = useControls();
  useEffect(() => {
    document.documentElement.classList.toggle('nokeys', !keys || !focus);
  }, [keys, focus]);
  return (
    <div className="strip">
      <span className="lbl">
        Speed
        <Seg
          label="Speed"
          now={speed}
          choose={(s: Speed) => {
            controls.choose({ speed: s });
          }}
          list={(['Slow', 'Normal', 'Fast'] as const).map((s) => ({ value: s, text: s }))}
        />
      </span>
      <span className="lbl">
        Keys
        <Switch
          label="Keyboard control"
          on={keys}
          set={(on) => {
            controls.choose({ keys: on });
          }}
        />
      </span>
      <p>
        {!keys ? (
          'Keyboard control is off. The buttons work.'
        ) : !focus ? (
          <b>Click this page to use the keys again.</b>
        ) : (
          <>
            <b>Hold</b> a key or a button to move, let go to stop. Open, Close, Level and positions: one press. <kbd>Shift</kbd> fast. <kbd>Esc</kbd> or <kbd>Space</kbd>{' '}
            STOP
          </>
        )}
      </p>
      <button type="button" className="b" aria-keyshortcuts="?" onClick={() => { app.pop(allKeys(app.info)); }}>
        <b>All keys</b> <kbd>?</kbd>
      </button>
      <LieButton />
    </div>
  ); // prettier-ignore
}

const ROWS = ['7890-', 'qwertyuiop', 'asdfghjkl', 'xnm'].map((row) => row.split(''));
const NAMES: Record<string, string> = { 'body-level': 'Level the body', 'grip-open': 'Open the gripper', 'grip-close': 'Close the gripper' }; // prettier-ignore
export function allKeys(info: RobotInfo) {
  const goes = new Map([
    ...Object.entries(GOES).map(([id, key]) => [key, id] as const),
    ...Object.keys(info.poses).map((pose) => [digitOf(info, pose), goPose(pose)] as const),
    ...Object.entries(ACTS).map(([id, { key }]) => [key, id] as const),
  ]);
  const cap = (key: string) => {
    const id = goes.get(key);
    if (!id) return null;
    const kind = id.startsWith('go-') || id.startsWith('grip') ? 'arm' : (id.split('-')[0] ?? '');
    return (
      <span key={key} className={`kc ${kind}`}>
        <Key name={key} />
        {ACTS[id]?.name ?? NAMES[id] ?? poseTitle(info, id.slice(3))}
      </span>
    );
  };
  return {
    near: null,
    ask: false,
    label: 'All keys',
    body: (
      <>
        <h2>All keys</h2>
        <div className="board">
          <div>
            <span className="kc stops"><kbd>Esc</kbd>STOP</span>
            <span className="kc stops"><kbd>Space</kbd>STOP while it moves or another has control</span>
            <span className="kc"><kbd>Shift</kbd>Fast while held</span>
          </div>
          {ROWS.map((row) => <div key={row[0]}>{row.map(cap)}</div>)}
          <div>{Object.keys(ARROWS).map(cap)}</div>
        </div>
        <p>
          A short press is one small step. Holding goes on until you let go. The keys of the top row, N, M and X go there by
          themselves; the same key again cancels. On Arm only the keys of the arm work, on the other screens only STOP.
        </p>
      </>
    ),
  }; // prettier-ignore
}

/** Where the camera looks, when it is not where the robot walks. */
export function CameraNote() {
  const { info, shape, state } = useApp();
  if (!shape) return null;
  const angles = measured(info, state);
  const aside = Math.round(looksAside(info, shape, angles) ?? 0);
  const turned = Math.abs(aside) > 15;
  if (!turned && floorInView(info, shape, angles) !== undefined) return null;
  const pose = lookDown(info, shape, angles);
  return (
    <div className="look">
      <span>
        {turned ? `Camera looks ${Math.abs(aside)} deg ${aside > 0 ? 'left' : 'right'}` : 'The way ahead is not in the picture'}
      </span>
      {turned && (
        <span className="wayon">
          <svg viewBox="0 0 24 24" aria-hidden="true" style={{ rotate: `${aside}deg` }}>
            <path d="M12 3L21 13H15.5V21H8.5V13H3Z" fill="currentColor" />
          </svg>
          <i>forward is this way</i>
        </span>
      )}
      {pose !== undefined && poseNow(info, state) !== pose && <Go id={goPose(pose)} name={poseTitle(info, pose)} keyName={digitOf(info, pose)} />}
    </div>
  ); // prettier-ignore
}
export const pointedPath = (id: string): Path | undefined => (isWalk(id) ? pathOf(id) : undefined);
