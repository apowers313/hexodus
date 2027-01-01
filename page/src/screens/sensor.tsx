// Any other sensor the robot's description names: its newest record as numbers.
import type { SensorIn } from '../contract/sensors.in.ts';
import { lastRow } from '../robot/sensors.ts';
import { blind, readable } from '../robot/words.ts';
import { useApp, useFeed } from '../ui/app.ts';
import { healthOf } from '../ui/pictures.tsx';
import { Facts } from '../ui/table.tsx';

export function SensorScreen({ name }: { name: string }) {
  const { info, view } = useApp();
  const sensor = info.sensors.find((s) => s.name === name);
  const want: SensorIn['want'] = Object.fromEntries((sensor?.kinds ?? []).map((k) => [k, 'table']));
  const reading = useFeed(sensor?.name, want, 200);
  if (!sensor) return <p className="noscan">Sensor not found</p>;
  const health = healthOf(reading, blind(view));
  const { item } = reading;
  const rows = item && health !== 'none' ? sensor.kinds.flatMap((kind) => lastRow(item, kind)) : [];
  return (
    <div className="single">
      <section className="job">
        <h1>{sensor.title}</h1>
        {health === 'paused' && <p>No data for {Math.round(reading.age ?? 0)} s.</p>}
        {rows.length ? (
          <Facts
            list={[
              ...rows.map(
                (r) =>
                  [
                    readable(r.name),
                    r.values.map((v) => (Number.isInteger(v) ? String(v) : v.toFixed(3))).join(', '),
                  ] as const,
              ),
              ['Rate', reading.rate ? `${Math.round(reading.rate)} Hz` : undefined],
            ]}
          />
        ) : (
          <p>{health === 'starting' ? 'Starting...' : 'No data'}</p>
        )}
      </section>
    </div>
  );
}
