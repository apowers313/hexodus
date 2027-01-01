import { useState } from 'react';
import type { MediaFile } from '../contract/http.ts';
import { api } from '../robot/api.ts';
import { coverUrl, fileName, fileUrl } from '../robot/media.ts';
import { blind } from '../robot/words.ts';
import { pictureEvery, useApp, useFeed } from '../ui/app.ts';
import { Button, LinkRow, Open, Seg } from '../ui/buttons.tsx';
import { cameraOf, CameraPicture, DepthPicture, distanceText, healthOf } from '../ui/pictures.tsx';
import { Facts } from '../ui/table.tsx';
import { limbText } from '../ui/values.tsx';
import { RecordVideo } from '../ui/video.tsx';
import './camera.css';

const CENTER: [number, number] = [0.5, 0.5];
const COLOR = { color: 'jpeg' } as const;
const DEPTH = { depth: 'raw' } as const;

export function Camera() {
  const app = useApp();
  const { info, view } = app;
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
  return (
    <div className="view">
      <div className="shows">
        {show !== 'depth' && <CameraPicture reading={video} />}
        {show !== 'color' && <DepthPicture reading={depth} every={every} at={at} setAt={setAt} />}
      </div>
      <aside>
        {deep && (
          <div>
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
          </div>
        )}
        <TakePicture />
        <RecordVideo />
        <Facts
          list={[
            ...(deep
              ? [
                  [
                    at === CENTER || show === 'color' ? 'Distance at center' : 'Distance at point',
                    seen === 'live' ? distanceText(depth.item, show === 'color' ? CENTER : at) : 'No data',
                  ] as const,
                ]
              : []),
            [
              'Frame rate',
              blind(view) || health === 'none'
                ? 'No data'
                : health === 'live'
                  ? `${Math.round(video.rate)} fps`
                  : health === 'paused'
                    ? 'Paused'
                    : 'Starting',
            ],
          ]}
        />
        <div className="lines">
          {info.joints.some((j) => j.direct) && (
            <LinkRow
              label="Aim the camera"
              value={limbText(app)}
              to={info.actions.includes('walk') ? '/drive' : '/servos'}
            />
          )}
          <LinkRow label="Media" to="/media" />
        </div>
      </aside>
    </div>
  );
}

/** Taken and kept by the robot, so it is there whatever becomes of this page. */
function TakePicture() {
  const { info } = useApp();
  const [taken, setTaken] = useState<MediaFile>();
  const [trouble, setTrouble] = useState('');
  const [busy, setBusy] = useState(false);
  const take = () => {
    setBusy(true);
    setTrouble('');
    void api
      .takePicture()
      .then(setTaken, (e: unknown) => {
        setTaken(undefined);
        setTrouble(e instanceof Error ? e.message : String(e));
      })
      .finally(() => setBusy(false));
  };
  return (
    <div className="taken">
      <Button look="main" busy={busy} act={take}>
        Take picture
      </Button>
      {trouble && (
        <p className="err" role="alert">
          {trouble}
        </p>
      )}
      {taken && (
        <>
          <p role="status">Picture saved on the robot</p>
          <img src={coverUrl(taken.name)} alt="The picture just taken" />
          <div className="two">
            <Open to={`/media/${taken.name}`}>Open in Media</Open>
            <a className="b" href={fileUrl(taken.name)} download={fileName(info.name, taken)}>
              <b>Download</b>
            </a>
          </div>
        </>
      )}
    </div>
  );
}
