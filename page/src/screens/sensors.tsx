// Sensors: what the robot measures of itself, and its computer as a section beside or under it.
import { useEffect, useRef } from 'react';
import { sensorRows } from '../robot/meters.ts';
import { SCAN } from '../robot/sensors.ts';
import { blind, bodyUnknown, deg } from '../robot/words.ts';
import { useApp, useFeed } from '../ui/app.ts';
import { LinkRow, Mark } from '../ui/buttons.tsx';
import { scannerOf } from '../ui/pictures.tsx';
import { otherSensors } from '../ui/screens.ts';
import { Facts, Table } from '../ui/table.tsx';
import { Bar, Computer, useMeters } from './computer.tsx';
import './sensors.css';

/** `computer`: the address asks for that section. */
export function Sensors({ computer }: { computer: boolean }) {
  const { info, state, view, faultList } = useApp();
  const [meters, wrong] = useMeters();
  const page = useRef<HTMLDivElement>(null);
  const toComputer = () => page.current?.querySelector('#computer')?.scrollIntoView();
  // the lidar runs anyway, and one scan a second costs little; the camera is not started for its rate
  useFeed(scannerOf(info)?.name, SCAN, 1000);

  const m = blind(view) ? undefined : meters;
  const there = m !== undefined;
  // once more when its tables have come: before, there is not enough under it to bring it to the top. A moment later,
  // because the frame begins every screen at its top
  useEffect(() => {
    const wait = computer ? setTimeout(toComputer) : undefined;
    return () => clearTimeout(wait);
  }, [computer, there]);
  const body = bodyUnknown(view) ? undefined : state;
  const volts = body && (body.battery.judged ?? body.battery.voltage);
  const charge = body?.battery.charge;
  const motion = body?.imu.at(-1);
  const pad = body?.gamepad;
  const silent = (name: string) => faultList.some((f) => f.key === `silent ${name}`);
  const sensors = m ? sensorRows(m, info, silent) : [];
  const axis = (k: number) => ({ head: 'XYZ'.charAt(k), number: true, of: (r: { at: number[] | undefined }) => r.at?.[k]?.toFixed(1) }); // prettier-ignore
  return (
    <div className="sensors" ref={page}>
      <div className="sgroups">
        <div>
          <div className="headrow">
            <h1>Sensors</h1>
            <button type="button" className="way" onClick={toComputer}>
              Computer
              <i className="chev down" />
            </button>
          </div>
          <div className="own">
            {info.battery && (
              <section className="box">
                <h2>Battery</h2>
                <Facts list={[
                  ['Charge', charge !== undefined && <span className="charge" key=""><Bar share={charge / 100} />{charge}%</span>],
                  ['Voltage', volts !== undefined && `${volts.toFixed(1)} V`],
                  ['Lowest, last 60 s', m?.battery_lowest !== undefined && `${m.battery_lowest.toFixed(1)} V`],
                ]} />
              </section>
            )}
            <section className="box">
              <h2>IMU tilt</h2>
              <Facts list={[
                ['Forward', body?.tilt && `${deg(body.tilt[1])} deg`],
                ['Right', body?.tilt && `${deg(body.tilt[0])} deg`],
              ]} />
            </section>
            <section className="box">
              <h2>IMU motion</h2>
              <Table label="IMU motion" keyOf={(r) => r.name} columns={[{ head: '', of: (r) => r.name }, axis(0), axis(1), axis(2)]}
                rows={[
                  { name: 'Turning (deg/s)', at: motion?.slice(1, 4).map((v) => (v * 180) / Math.PI) },
                  { name: 'Acceleration (m/s2)', at: motion?.slice(4, 7) },
                ]} />
            </section>
            {sensors.length > 0 && (
              <section className="box">
                <h2>Sensor data</h2>
                <Table label="Sensor data" keyOf={(r) => r.key} rows={sensors} columns={[
                  { head: 'Sensor', of: (r) => r.name },
                  { head: 'Rate (Hz)', number: true, of: (r) => r.rate },
                  { head: 'Last reading', of: (r) => (r.odd ? <Mark level="caution" word={r.last} /> : r.last) },
                  { head: 'Reconnects', number: true, of: (r) => r.reconnects },
                ]} />
                {m?.usb_again !== undefined && <Facts list={[['USB reconnects', String(m.usb_again)]]} />}
              </section>
            )}
            {otherSensors(info).map((s) => <LinkRow key={s.name} label={s.title} to={`/sensors/${s.name}`} />)}
            <section className="box">
              <h2>Gamepad</h2>
              <Facts list={pad
                ? [['State', 'Connected, display only'], ['Axes', pad.axes.map((a) => a.toFixed(1)).join(', ')],
                  ['Buttons pressed', pad.buttons.flatMap((on, i) => (on ? [i + 1] : [])).join(', ') || 'None']]
                : [['State', body && 'Not connected']]} />
            </section>
          </div>
        </div>
        <Computer m={m} wrong={blind(view) ? 'No data' : m ? '' : wrong} />
      </div>
    </div>
  ); // prettier-ignore
}
