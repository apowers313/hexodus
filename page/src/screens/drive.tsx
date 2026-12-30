// The one screen for walking: camera and lidar side by side, the controls under them.
import { useEffect } from 'react';
import { floorInView, lookDown, measured, steer, toPose, walk, type Speed, type Walk } from '../robot/moves.ts';
import { ready, slow, useApp, useFeed } from '../ui/app.ts';
import { LieButton, NextStep } from '../ui/banner.tsx';
import { BodyDrawing } from '../ui/body.tsx';
import { Button, Move, Seg, Switch } from '../ui/buttons.tsx';
import { AroundPicture, cameraOf, CameraPicture, healthOf, nearestTo, scannerOf } from '../ui/pictures.tsx';
import { pictureEvery } from '../ui/app.ts';
import { press, stepOnce } from '../ui/press.ts';
import { MoveSign } from '../ui/signs.tsx';
import { speedText, tiltText, useExplain } from '../ui/values.tsx';
import { direction } from '../robot/sensors.ts';
import { blind } from '../robot/words.ts';

const WAYS: { way: Walk; key: string; name: string }[] = [
  { way: 'turn-left', key: 'Q', name: 'Turn left' },
  { way: 'forward', key: 'W', name: 'Walk forward' },
  { way: 'turn-right', key: 'E', name: 'Turn right' },
  { way: 'left', key: 'A', name: 'Step left' },
  { way: 'back', key: 'S', name: 'Walk backward' },
  { way: 'right', key: 'D', name: 'Step right' },
];
const PAUSED = 'Video paused. Only single steps are possible.';

export function Drive() {
  const app = useApp();
  const { info, shape, state, view, live, choices, choose } = app;
  const ask = useExplain();
  const camera = cameraOf(info);
  const scanner = scannerOf(info);
  const video = useFeed(camera?.name, { color: 'jpeg' }, pictureEvery(view));
  const scan = useFeed(scanner?.name, { scan: 'raw' }, 100);
  const seeing = healthOf(video, blind(view));
  const scanning = healthOf(scan, blind(view));

  const go = ready(app);
  const off = slow(view);
  // without a fresh picture the robot goes only one step at a time
  const why = camera && seeing !== 'live' ? PAUSED : '';
  const step = choices.mode === 'step' || why !== '';
  // the number is chosen and shown in Step mode only
  const steps = step && !why ? choices.steps : 1;
  const { motion: going } = view;
  const run = going?.run;
  // what was begun with a fresh picture, or a fresh scan, does not go on without it
  const unseen =
    going && (going.kind === 'steer' ? step || scanning !== 'live' : why !== '' && (run?.steps ?? Infinity) > 1);
  const { speed, keys } = choices;
  const angles = measured(info, state);
  const pose = shape && camera ? lookDown(info, shape, angles) : undefined;
  const aim =
    go &&
    !off &&
    shape &&
    pose !== undefined &&
    state?.cannot.joints === undefined &&
    floorInView(info, shape, angles) === undefined;

  const whyNot = (way: Walk) =>
    off || (way === 'back' && !step && speed !== 'Slow' ? 'Set the speed to Slow to walk backward' : '');
  const motion = (way: Walk, once: boolean) => (once ? walk(info, way, speed, steps) : walk(info, way, speed));

  useEffect(() => {
    if (!keys || !go) return;
    const down = (e: KeyboardEvent) => {
      if (e.ctrlKey || e.metaKey || e.altKey) {
        live.letGo();
        return;
      } // a shortcut of the browser is never a drive key
      const found = WAYS.find((w) => w.key.toLowerCase() === e.key.toLowerCase());
      const { target } = e;
      if (!found || e.repeat || document.querySelector('#pop')) return;
      if (target instanceof HTMLElement && /INPUT|SELECT|TEXTAREA/.test(target.tagName)) return;
      if (live.view.motion?.run) {
        live.letGo();
        return;
      } // any drive key cancels a run of steps
      const no = whyNot(found.way);
      if (no) {
        live.note(no);
        return;
      }
      if (step) {
        stepOnce(walk(info, found.way, speed, 1));
        return;
      }
      const button = document.querySelector<HTMLElement>(`[data-move="${found.way}"]`);
      if (button) press(button, walk(info, found.way, speed), true);
    };
    addEventListener('keydown', down);
    return () => removeEventListener('keydown', down);
  });
  useEffect(() => {
    if (!unseen) return;
    live.letGo();
    if (why) live.note(why);
  }, [unseen, why, live]);
  // leaving the screen is letting go
  useEffect(() => () => live.letGo(), [live]);

  const near = scan.item && (scanning === 'live' || scanning === 'paused') ? nearestTo(app, scan.item) : undefined;
  const nearText =
    scanning === 'paused'
      ? 'Paused'
      : near
        ? `${near[1].toFixed(2)} m ${direction(near[0])}`
        : scanning === 'live'
          ? 'Nothing near'
          : 'No data';
  const next = go ? null : <NextStep drive />;
  return (
    <div className={`drive ${camera ? '' : 'nocam'}`}>
      {camera && (
        <section className="pane">
          <h2>{camera.title}</h2>
          <CameraPicture reading={video}>
            <div className="cap">{(view.motion?.path?.[0] ?? 0) < 0 && <span>No view behind the robot</span>}</div>
          </CameraPicture>
        </section>
      )}
      <section className="pane aro">
        <h2>{scanner?.title ?? 'Robot'}</h2>
        {scanner ? (
          <AroundPicture
            reading={scan}
            steer={
              go && !off && !step && scanning === 'live'
                ? {
                    hint: !choices.steered,
                    turn: (path) => live.steer(path),
                    start: (el, path) => {
                      choose({ steered: true });
                      return press(el, steer(info, speed, path));
                    },
                  }
                : undefined
            }
          />
        ) : (
          <BodyDrawing info={info} />
        )}
        <div className="facts">
          {scanner && (
            <button type="button" className="fact" onClick={(e) => ask('lidar', e.currentTarget)}>
              Nearest <b>{nearText}</b>
            </button>
          )}
          <button type="button" className="fact" onClick={(e) => ask('tilt', e.currentTarget)}>
            Tilt <b>{tiltText(app)}</b>
          </button>
          <button type="button" className="fact" onClick={(e) => ask('speed', e.currentTarget)}>
            Speed <b>{speedText(app)}</b>
          </button>
        </div>
        {go && (
          <div className="two">
            <LieButton />
          </div>
        )}
      </section>
      {aim && !run && (
        <div className="aimfirst">
          <Move
            name={step ? 'Lower camera' : 'Hold to lower camera'}
            kind={`pose:${pose}`}
            motion={(once) => toPose(info, pose, once, () => live.get().state)}
          >
            <b>{step ? 'Lower camera' : 'Hold to lower camera'}</b>
          </Move>
        </div>
      )}
      {go ? (
        <div
          className={`ctl ${view.finished ? 'fin' : ''}`}
          onPointerDownCapture={(e) => view.finished && e.stopPropagation()}
          onClickCapture={(e) => view.finished && e.stopPropagation()}
        >
          {run && run.steps > 1 ? (
            <div className="runbox">
              <span>
                Step {view.step} of {run.steps}
              </span>
              <progress max={run.steps} value={view.step} />
              <Button look="cancel" act={() => live.letGo()}>
                Cancel
              </Button>
            </div>
          ) : (
            <div className="pad">
              {WAYS.map(({ way, key, name }) => (
                <Move
                  key={way}
                  name={name}
                  kind={way}
                  look={`k-${way}`}
                  why={whyNot(way)}
                  shortcut={keys ? key : undefined}
                  motion={(once) => motion(way, once || step)}
                >
                  {keys && <kbd>{key}</kbd>}
                  <MoveSign way={way} />
                </Move>
              ))}
            </div>
          )}
          <div className="mid">
            <div className="opts">
              <Seg
                label="How to move"
                now={step ? 'step' : 'press'}
                choose={(mode) => choose({ mode })}
                list={[
                  { value: 'press', text: 'Continuous', why },
                  { value: 'step', text: 'Step' },
                ]}
              />
              <span className="lbl">
                {step ? 'Steps' : 'Speed'}
                {step ? (
                  <Seg
                    label="Steps"
                    now={steps}
                    choose={(n) => choose({ steps: n })}
                    list={[1, 3, 10].map((n) => ({ value: n, text: String(n), why: n > 1 ? why : '' }))}
                  />
                ) : (
                  <Seg
                    label="Speed"
                    now={speed}
                    choose={(s: Speed) => choose({ speed: s })}
                    list={(['Slow', 'Normal', 'Fast'] as const).map((s) => ({ value: s, text: s }))}
                  />
                )}
              </span>
            </div>
            <div className="keys">
              <span>Keyboard control</span>
              <Switch label="Keyboard control" on={keys} set={(on) => choose({ keys: on })} />
              <p>
                {keys ? (step ? 'Press a key to step, Esc to stop' : 'Hold a key to move, Esc to stop') : 'Esc to stop'}
              </p>
            </div>
          </div>
        </div>
      ) : (
        next && <div className="ctl wait">{next}</div>
      )}
    </div>
  );
}
