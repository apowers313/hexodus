// The one screen for walking: camera, lidar and the robot from the side; under them the controls of walking, body and arm.
import { useEffect, useState } from 'react';
import { ready, slow, useApp, useFeed } from '../ui/app.ts';
import { NextStep } from '../ui/banner.tsx';
import { isWalk, wayOf } from '../ui/controls.ts';
import { ArmGroup, BodyGroup, CameraNote, Strip, useControls, WalkGroup } from '../ui/groups.tsx';
import { AroundPicture, cameraOf, CameraPicture, healthOf, nearestTo, scannerOf } from '../ui/pictures.tsx';
import { pictureEvery } from '../ui/app.ts';
import { SidePicture } from '../ui/side.tsx';
import { speedText, tiltText, useExplain } from '../ui/values.tsx';
import { direction, SCAN } from '../robot/sensors.ts';
import { speedNow, type Way, wayOfOther } from '../robot/way.ts';
import { blind, deg, other } from '../robot/words.ts';

/** What the line in the pictures says: until when, and how far. */
function lineText([ahead, left, turn, seconds]: Way, steps: number | undefined): string {
  const [far, turned] = [Math.hypot(ahead, left) * seconds, Math.abs(deg(turn * seconds))];
  const how = [far >= 0.005 && `${far.toFixed(2)} m`, turned && `turn ${turned} deg`].filter(Boolean).join(', ');
  const when = steps ? (steps > 1 ? `${steps} steps` : 'One step') : `Next ${Number(seconds.toFixed(1))} s`;
  return `${when}: ${how || '0 m'}`;
}

export function Drive() {
  const app = useApp();
  const { info, view } = app;
  const [controls, { steered, steps }] = useControls();
  const ask = useExplain();
  const camera = cameraOf(info);
  const scanner = scannerOf(info);
  const video = useFeed(camera?.name, { color: 'jpeg' }, pictureEvery(view));
  const scan = useFeed(scanner?.name, SCAN, 100);
  const seeing = healthOf(video, blind(view));
  const scanning = healthOf(scan, blind(view));
  const go = ready(app);
  // the pointer is on a control: what it would do is drawn, and nothing moves
  const [pointed, setPointed] = useState('');
  const [pose, setPose] = useState('');

  // what was begun with a fresh picture, or a fresh scan, does not go on without it
  const [sees, scans] = [!camera || seeing === 'live', scanning === 'live'];
  useEffect(() => {
    controls.see(sees, scans);
    return () => {
      controls.see(true, true);
    };
  }, [controls, sees, scans]);
  // leaving the screen is letting go
  useEffect(() => () => { controls.letGoAll(); }, [controls]); // prettier-ignore

  const near = scan.item && (scanning === 'live' || scanning === 'paused') ? nearestTo(app, scan.item) : undefined;
  const nearText =
    scanning === 'paused'
      ? 'Paused'
      : near
        ? `${near[1].toFixed(2)} m ${direction(near[0])}`
        : scanning === 'live'
          ? 'Nothing near'
          : 'No data';
  // the speed is what the robot says that it walks, and until it has said it, what was ordered
  const [mine, speed] = [view.motion?.way, speedNow(app.state)];
  const pointing = !view.motion && go && isWalk(pointed);
  const way: Way | undefined = mine
    ? [speed?.[0] ?? mine[0], speed?.[1] ?? mine[1], speed?.[2] ?? mine[2], mine[3]]
    : pointing ? wayOf(info, pointed, steps) : other(view) ? wayOfOther(app.state) : undefined; // prettier-ignore
  const groups = [
    <WalkGroup key="walk" />,
    info.actions.includes('pose') && <BodyGroup key="body" />,
    info.joints.some((j) => j.direct) && <ArmGroup key="arm" point={setPose} />,
  ];
  return (
    <div className="drive">
      <div className="pics">
        {camera && (
          <section className="pane">
            <h2>{camera.title}</h2>
            <CameraPicture reading={video} way={way}>
              <CameraNote />
              <div className="cap">{(way?.[0] ?? 0) < 0 && <span>No view behind the robot</span>}</div>
            </CameraPicture>
          </section>
        )}
        {scanner && (
          <section className="pane aro">
            <h2>{scanner.title}, from above</h2>
            <AroundPicture
              reading={scan}
              way={way}
              label={way && lineText(way, pointing ? steps : undefined)}
              steer={
                go && !slow(view) && sees && scans
                  ? {
                      hint: !steered,
                      on: controls.isSteering,
                      turn: (to) => controls.steer(to),
                      start: (to, by) => controls.steer(to, by),
                    }
                  : undefined
              }
            />
            <div className="facts">
              <button type="button" className="fact" onClick={(e) => { ask('lidar', e.currentTarget); }}>
                Nearest <b>{nearText}</b>
              </button>
            </div>
          </section>
        )}
        <section className="pane">
          <h2>Robot from the side</h2>
          <SidePicture point={go ? pose : ''} />
          <div className="facts">
            <button type="button" className="fact" onClick={(e) => { ask('tilt', e.currentTarget); }}>
              Tilt <b>{tiltText(app)}</b>
            </button>
            <button type="button" className="fact" onClick={(e) => { ask('speed', e.currentTarget); }}>
              Speed <b>{speedText(app)}</b>
            </button>
          </div>
        </section>
      </div>
      {go ? (
        <>
          <Strip />
          <div
            className="ctl"
            onPointerOver={(e) => { setPointed((e.target as Element).closest<HTMLElement>('[data-act]')?.dataset['act'] ?? ''); }}
            onPointerLeave={() => { setPointed(''); }}
          >
            {groups}
          </div>
        </>
      ) : (
        <div className="ctl wait">
          <NextStep drive />
        </div>
      )}
    </div>
  ); // prettier-ignore
}
