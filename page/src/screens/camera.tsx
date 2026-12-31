import { useEffect, useState } from 'react';
import { download, fileName, keepPicture } from '../robot/pictures.ts';
import { blind } from '../robot/words.ts';
import { pictureEvery, useApp, useFeed } from '../ui/app.ts';
import { Button, LinkRow, Open, Row, Seg } from '../ui/buttons.tsx';
import { cameraOf, CameraPicture, DepthPicture, distanceText, healthOf } from '../ui/pictures.tsx';
import { limbText } from '../ui/values.tsx';

const CENTER: [number, number] = [0.5, 0.5];
const COLOR = { color: 'jpeg' } as const;
const DEPTH = { depth: 'raw' } as const;
interface Taken {
  url: string;
  file: string;
  /** Media has it too */
  kept: boolean;
}

export function Camera() {
  const app = useApp();
  const { info, view, live } = app;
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
  const [taken, setTaken] = useState<Taken>();
  const url = taken?.url;
  useEffect(
    () => () => {
      if (url) URL.revokeObjectURL(url);
    },
    [url],
  );
  const take = async () => {
    const jpeg = video.item?.parts.get('color')?.bytes;
    if (health !== 'live' || !jpeg?.byteLength) {
      live.note('No picture taken: there is no video now');
      return;
    }
    const made = { url: URL.createObjectURL(new Blob([jpeg], { type: 'image/jpeg' })), file: fileName(info.name, Date.now()) };
    download(made.url, made.file);
    const kept = await keepPicture(jpeg).then(() => true, () => false);
    setTaken({ ...made, kept });
  }; // prettier-ignore
  return (
    <div className="view">
      <div className="shows">
        {show !== 'depth' && <CameraPicture reading={video} />}
        {show !== 'color' && <DepthPicture reading={depth} every={every} at={at} setAt={setAt} />}
      </div>
      <aside className="side">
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
        <div>
          <Button look="main" act={() => void take()}>
            Take picture
          </Button>
        </div>
        {taken && (
          <div className="taken" role="status">
            <img src={taken.url} alt="The picture just taken" />
            <p>
              Saved to the downloads of this browser: <b>{taken.file}</b>
            </p>
            {taken.kept ? <Open to="/media">Open Media</Open> : <p>Media can't keep it in this browser.</p>}
          </div>
        )}
        <div className="lines">
          {deep && (
            <Row label={at === CENTER || show === 'color' ? 'Distance at center' : 'Distance at point'}>
              {seen === 'live' ? distanceText(depth.item, show === 'color' ? CENTER : at) : 'No data'}
            </Row>
          )}
          <Row label="Frame rate">
            {blind(view) || health === 'none'
              ? 'No data'
              : health === 'live'
                ? `${Math.round(video.rate)} fps`
                : health === 'paused'
                  ? 'Paused'
                  : 'Starting'}
          </Row>
        </div>
        <div className="lines">
          {info.joints.some((j) => j.direct) && <LinkRow label="Arm" value={limbText(app)} to="/arm" />}
          <LinkRow label="Media" to="/media" />
        </div>
      </aside>
    </div>
  );
}
