// Lidar: the map whole, with its zoom and its values over its corners.
import { useState } from 'react';
import { SCAN } from '../robot/sensors.ts';
import { blind, upper } from '../robot/words.ts';
import { useApp, useFeed } from '../ui/app.ts';
import { Button } from '../ui/buttons.tsx';
import { LidarMap, useNear } from '../ui/map.tsx';
import { healthOf, scannerOf } from '../ui/pictures.tsx';
import { Sign } from '../ui/signs.tsx';
import { Facts } from '../ui/table.tsx';

const ZOOM = [0.7, 1, 1.5];

export function Lidar() {
  const { info, view } = useApp();
  const [zoom, setZoom] = useState(1);
  const reading = useFeed(scannerOf(info)?.name, SCAN, 100);
  const health = healthOf(reading, blind(view));
  const live = (text: string | undefined) => (health === 'live' ? text : undefined);
  const near = useNear(reading);
  return (
    <div className="lidarscreen">
      <h1>{scannerOf(info)?.title ?? 'Lidar'}</h1>
      <div className="mapbox" onWheel={(e) => setZoom((z) => Math.min(2, Math.max(0, z - Math.sign(e.deltaY))))}>
        <LidarMap reading={reading} zoom={ZOOM[zoom] ?? 1} whole />
        <div className="mapzoom">
          <Button name="Zoom in" act={() => setZoom(zoom + 1)} why={zoom < 2 ? '' : 'Fully zoomed in'}>
            <Sign name="plus" />
          </Button>
          <Button name="Zoom out" act={() => setZoom(zoom - 1)} why={zoom ? '' : 'Fully zoomed out'}>
            <Sign name="minus" />
          </Button>
        </div>
        <div className="mapfacts">
          <Facts
            list={[
              ['Nearest', live(near?.text ?? 'None')],
              ['Direction', live(near && upper(near.way))],
              ['Scan rate', live(reading.rate ? `${reading.rate.toFixed(1)} Hz` : undefined)],
            ]}
          />
        </div>
      </div>
    </div>
  );
}
