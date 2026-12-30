import { useState } from 'react';
import { keepPicture } from '../robot/pictures.ts';
import { blind } from '../robot/words.ts';
import { pictureEvery, useApp, useFeed } from '../ui/app.ts';
import { Button, LinkRow, Row, Seg } from '../ui/buttons.tsx';
import { cameraOf, CameraPicture, DepthPicture, distanceText, healthOf } from '../ui/pictures.tsx';
import { limbText } from '../ui/values.tsx';

const CENTER: [number, number] = [0.5, 0.5];

export function Camera() {
  const app = useApp();
  const { info, view, live } = app;
  const camera = cameraOf(info);
  const deep = camera?.kinds.includes('depth') === true;
  const [show, setShow] = useState<'color' | 'depth' | 'both'>('color');
  const [at, setAt] = useState(CENTER);
  // the distance at the center needs the depth, but not as often as its picture
  const video = useFeed(camera?.name, deep ? { color: 'jpeg', depth: 'raw' } : { color: 'jpeg' }, pictureEvery(view));
  const health = healthOf(video, blind(view));
  const fresh = health === 'live';
  const save = () => {
    const jpeg = video.item?.parts.get('color')?.bytes;
    if (jpeg)
      void keepPicture(jpeg).then(
        () => live.note('Picture saved'),
        () => live.note("This browser can't keep pictures"),
      );
  };
  return (
    <div className="view">
      <div className="shows">
        {show !== 'depth' && <CameraPicture reading={video} />}
        {show !== 'color' && <DepthPicture reading={video} at={at} setAt={setAt} />}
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
        {fresh && (
          <div>
            <Button look="main" act={save}>
              Take picture
            </Button>
          </div>
        )}
        <div className="lines">
          {deep && (
            <Row label={at === CENTER || show === 'color' ? 'Distance at center' : 'Distance at point'}>
              {fresh ? distanceText(video.item, show === 'color' ? CENTER : at) : 'No data'}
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
          {info.joints.some((j) => j.direct) && <LinkRow label="Limb" value={limbText(app)} to="/limb" />}
          <LinkRow label="Media" to="/media" />
        </div>
      </aside>
    </div>
  );
}
