import { useState } from 'react';
import { direction, SCAN } from '../robot/sensors.ts';
import { blind } from '../robot/words.ts';
import { useApp, useFeed } from '../ui/app.ts';
import { Button } from '../ui/buttons.tsx';
import { AroundPicture, healthOf, nearestTo, scannerOf } from '../ui/pictures.tsx';
import { Facts } from '../ui/table.tsx';

const ZOOM = [0.5, 1, 2];

export function Lidar() {
  const app = useApp();
  const { info, view } = app;
  const [zoom, setZoom] = useState(1);
  const reading = useFeed(scannerOf(info)?.name, SCAN, 100);
  const health = healthOf(reading, blind(view));
  const live = (text: string) => (health === 'live' ? text : health === 'paused' ? 'Paused' : 'No data');
  const near = reading.item && nearestTo(app, reading.item);
  return (
    <div className="view" onWheel={(e) => setZoom((z) => Math.min(2, Math.max(0, z - Math.sign(e.deltaY))))}>
      <AroundPicture reading={reading} zoom={ZOOM[zoom]} />
      <aside>
        <div className="two">
          <Button act={() => setZoom(zoom - 1)} why={zoom ? '' : 'This is the widest view'}>
            Zoom out
          </Button>
          <Button act={() => setZoom(zoom + 1)} why={zoom < 2 ? '' : 'This is the closest view'}>
            Zoom in
          </Button>
        </div>
        <Facts
          list={[
            ['Nearest', live(near ? `${near[1].toFixed(2)} m ${direction(near[0])}` : 'Nothing near')],
            ['Scan rate', live(`${Math.round(reading.rate)} a second`)],
          ]}
        />
      </aside>
    </div>
  );
}
