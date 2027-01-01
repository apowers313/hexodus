// Camera: the picture whole, in color, as depth or both, and what can be done with it.
import { useState } from 'react';
import { api } from '../robot/api.ts';
import { clock } from '../robot/media.ts';
import { blind } from '../robot/words.ts';
import { pictureEvery, useApp, useFeed } from '../ui/app.ts';
import { said } from '../ui/asked.ts';
import { Button, Seg } from '../ui/buttons.tsx';
import { Mistake } from '../ui/form.tsx';
import { cameraOf, CameraPicture, DepthPicture, distanceText, healthOf } from '../ui/pictures.tsx';
import { Sign } from '../ui/signs.tsx';
import { Facts } from '../ui/table.tsx';
import { RecordVideo } from '../ui/video.tsx';
import './camera.css';

const CENTER: [number, number] = [0.5, 0.5];
const COLOR = { color: 'jpeg' } as const;
const DEPTH = { depth: 'raw' } as const;

export function Camera() {
  const { info, view, recorder, go } = useApp();
  const camera = cameraOf(info);
  const deep = camera?.kinds.includes('depth') === true;
  const [show, setShow] = useState<'color' | 'depth' | 'both'>('color');
  const [at, setAt] = useState(CENTER);
  const video = useFeed(camera?.name, COLOR, pictureEvery(view));
  // A depth picture is ten times as large as one in color: asked for as often, the two would fill the Wi-Fi.
  // The distance at the center needs it still less often.
  const every = show === 'color' ? 1000 : Math.max(200, pictureEvery(view));
  const depth = useFeed(deep ? camera.name : undefined, DEPTH, every);
  const health = healthOf(video, blind(view));
  const seen = healthOf(depth, blind(view), every);
  const arm = info.joints.some((j) => j.direct);
  const filmed = recorder.seconds();
  return (
    <div className="camera">
      <div className={`shows ${show}`}>
        {show !== 'depth' && <CameraPicture whole reading={video} />}
        {show === 'both' && <span className="picname">Color</span>}
        {show !== 'color' && <DepthPicture reading={depth} every={every} at={at} setAt={setAt} />}
        {show === 'both' && <span className="picname depthof">Depth</span>}
      </div>
      <div className="ctl">
        {deep && (
          <Seg
            label="Show"
            now={show}
            choose={setShow}
            list={[
              { value: 'color', text: 'Color' },
              { value: 'depth', text: 'Depth' },
              { value: 'both', text: 'Both' },
            ]}
          />
        )}
        <TakePhoto />
        <RecordVideo />
        <Facts
          list={[
            ...(deep
              ? [
                  [
                    at === CENTER || show === 'color' ? 'Distance at center' : 'Distance at point',
                    seen === 'live' ? distanceText(depth.item, show === 'color' ? CENTER : at) : undefined,
                  ] as const,
                ]
              : []),
            [
              'Frame rate',
              blind(view) || health === 'none'
                ? undefined
                : health === 'live'
                  ? `${Math.round(video.rate)} fps`
                  : health === 'paused'
                    ? 'Paused'
                    : 'Starting...',
            ],
            ...(filmed === undefined ? [] : [['Recording', clock(filmed)] as const]),
          ]}
        />
        {arm && (
          <button
            type="button"
            className="way"
            onClick={() => go(info.actions.includes('walk') ? '/drive' : '/servos')}
          >
            Arm controls <i className="chev" />
          </button>
        )}
      </div>
    </div>
  );
}

/** Taken and kept by the robot, so it is there whatever becomes of this page: in Media. */
function TakePhoto() {
  const { live } = useApp();
  const [trouble, setTrouble] = useState('');
  const [busy, setBusy] = useState(false);
  const take = () => {
    setBusy(true);
    setTrouble('');
    void api
      .takePicture()
      .then(
        () => live.note('Photo saved'),
        (e: unknown) => setTrouble(said(e)),
      )
      .finally(() => setBusy(false));
  };
  return (
    <>
      <Button look="main" busy={busy} act={take}>
        {!busy && <Sign name="camera" />} Take photo
      </Button>
      <Mistake>{trouble}</Mistake>
    </>
  );
}
