import { useState } from 'react';
import { direction } from '../robot/sensors.ts';
import { blind } from '../robot/words.ts';
import { useApp, useFeed } from '../ui/app.ts';
import { Button, Row } from '../ui/buttons.tsx';
import { AroundPicture, healthOf, nearestTo, scannerOf } from '../ui/pictures.tsx';

const ZOOM = [0.5, 1, 2];

export function Lidar() {
  const app = useApp();
  const { info, view } = app;
  const [zoom, setZoom] = useState(1);
  const reading = useFeed(scannerOf(info)?.name, { scan: 'raw' }, 100);
  const health = healthOf(reading, blind(view));
  const live = (text: string) => (health === 'live' ? text : health === 'paused' ? 'Paused' : 'No data');
  const near = reading.item && nearestTo(app, reading.item);
  return (
    <div className="view" onWheel={(e) => setZoom((z) => Math.min(2, Math.max(0, z - Math.sign(e.deltaY))))}>
      <AroundPicture reading={reading} zoom={ZOOM[zoom]} />
      <aside className="side">
        <div className="two">
          <Button act={() => setZoom(zoom - 1)} why={zoom ? '' : 'This is the widest view'}>
            Zoom out
          </Button>
          <Button act={() => setZoom(zoom + 1)} why={zoom < 2 ? '' : 'This is the closest view'}>
            Zoom in
          </Button>
        </div>
        <div className="lines">
          <Row label="Nearest">{live(near ? `${near[1].toFixed(2)} m ${direction(near[0])}` : 'Nothing near')}</Row>
          <Row label="Scan rate">{live(`${Math.round(reading.rate)} a second`)}</Row>
        </div>
      </aside>
    </div>
  );
}
