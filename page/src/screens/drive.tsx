// The one screen for walking: camera, lidar and the robot from the side; under them the controls of walking, body and arm.
import { useEffect, useState } from 'react';
import { ready, slow, useApp, useFeed } from '../ui/app.ts';
import { NextStep } from '../ui/banner.tsx';
import { ArmGroup, BodyGroup, CameraNote, pointedPath, Strip, useControls, WalkGroup } from '../ui/groups.tsx';
import { AroundPicture, cameraOf, CameraPicture, healthOf, nearestTo, scannerOf } from '../ui/pictures.tsx';
import { pictureEvery } from '../ui/app.ts';
import { SidePicture } from '../ui/side.tsx';
import { speedText, tiltText, useExplain } from '../ui/values.tsx';
import { direction, SCAN } from '../robot/sensors.ts';
import { blind } from '../robot/words.ts';

export function Drive() {
  const app = useApp();
  const { info, view } = app;
  const [controls, { steered }] = useControls();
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
  const path = view.motion ? view.motion.path : go ? pointedPath(pointed) : undefined;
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
            <CameraPicture reading={video} path={path}>
              <CameraNote />
              <div className="cap">{(path?.[0] ?? 0) < 0 && <span>No view behind the robot</span>}</div>
            </CameraPicture>
          </section>
        )}
        {scanner && (
          <section className="pane aro">
            <h2>{scanner.title}, from above</h2>
            <AroundPicture
              reading={scan}
              path={path}
              steer={
                go && !slow(view) && sees && scans
                  ? {
                      hint: !steered,
                      on: controls.isSteering,
                      turn: (to) => controls.steer(to),
                      start: (to) => controls.steer(to, true),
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
