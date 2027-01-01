// Maintenance: the system check, the check of the servos, and what is level.
import { useState } from 'react';
import type { CheckItem, CheckReport } from '../../contract/http.ts';
import type { State } from '../../contract/live.out.ts';
import { api, Refused } from '../../robot/api.ts';
import { count, isDown, lost, tiltOf } from '../../robot/words.ts';
import { useApp } from '../../ui/app.ts';
import { said, useAsked } from '../../ui/asked.ts';
import { Button, Open } from '../../ui/buttons.tsx';
import { Box, Mistake } from '../../ui/form.tsx';
import { FarEnd, Result, Table } from '../../ui/table.tsx';
import { temps } from '../../ui/temp.tsx';
import { timeText } from '../home.tsx';
import { CheckServos } from './check-servos.tsx';

export const Maintenance = () => (
  <>
    <SystemCheck />
    <CheckServos />
    <Calibrate />
  </>
);

// ---------------------------------------------------------------- system check

const SERIOUS = new Set(['guard', 'board', 'joints', 'settings', 'motion', 'battery', 'storage']);
const WHERE: Record<string, string> = {
  joints: '/servos',
  settings: '/settings/robot',
  release: '/settings/system',
  host: '/settings/system',
};
export const askCheck = () => api.check();
export const problems = (report: CheckReport) => report.items.filter((i) => i.ok === false).length;
export const problemsText = (n: number) => (n ? `${count(n, 'problem', 'problems')} found` : 'No problems found');
const wordOf = (item: CheckItem) =>
  item.ok === undefined ? 'Not checked' : item.ok ? 'OK' : SERIOUS.has(item.name) ? 'Failed' : 'Warning';
/** A measured value, or what is wrong. That a part answers is said by its OK. */
const valueOf = ({ ok, text, fix }: CheckItem) =>
  ok === false ? `${text} ${fix ?? ''}`.trim() : ok === undefined || /\d/.test(text) ? text.replace(/\.$/, '') : '';

function SystemCheck() {
  const { info, history } = useApp();
  const [report, again, wrong] = useAsked<CheckReport>(askCheck);
  const [seen, setSeen] = useState<CheckReport>();
  const checking = report === seen && !wrong;
  const to = ({ name }: CheckItem) =>
    name === 'sensor_scan'
      ? '/lidar'
      : name.startsWith('sensor_')
        ? info.sensors.find((s) => `sensor_${s.name}` === name)?.kinds.includes('color')
          ? '/camera'
          : `/sensors/${name.slice(7)}`
        : WHERE[name];
  const bad = report ? problems(report) : 0;
  const worst = report?.items.some((i) => wordOf(i) === 'Failed') ? 'Failed' : bad ? 'Warning' : 'OK';
  return (
    <Box title="System check">
      <div className="acts">
        <span role="status" className="acts">
          {checking ? (
            'Checking...'
          ) : report ? (
            <>
              <Result word={worst} /> <b>{problemsText(bad)}</b>{' '}
              <span className="soft">
                Checked {timeText(report.time ? Date.parse(report.time) : history.timeOf(report.now))}
              </span>
            </>
          ) : (
            wrong
          )}
        </span>
        <FarEnd>
          <Button look="main" busy={checking} act={() => {
              setSeen(report);
              again();
            }}>
            Check again
          </Button>
        </FarEnd>
      </div>
      {report && (
        <Table<CheckItem>
          label="System check"
          columns={[
            { head: 'Check', of: (i) => i.title },
            { head: 'Result', of: (i) => <Result word={wordOf(i)} /> },
            {
              head: 'Value',
              number: true,
              of: (i) => {
                const link = i.ok === false && to(i);
                if (!valueOf(i)) return undefined;
                return link ? <span className="acts">{temps(valueOf(i))} <Open to={link}>Open</Open></span> : temps(valueOf(i)); // prettier-ignore
              },
            },
          ]}
          rows={report.items}
          keyOf={(i) => i.name}
        />
      )}
    </Box>
  ); // prettier-ignore
}

// ---------------------------------------------------------------- the tilt sensor: what is level

const LEVEL_MS = 2000;
function Calibrate() {
  const { state, live, view } = useApp();
  const [busy, setBusy] = useState(false);
  const [wrong, setWrong] = useState('');
  const [saved, setSaved] = useState(false);
  const measure = async () => {
    setBusy(true);
    setWrong('');
    setSaved(false);
    const samples: State['imu'] = [];
    let round = 0;
    const end = live.subscribe(() => {
      const now = live.get().state;
      if (!now || now.round === round) return;
      round = now.round;
      samples.push(...now.imu);
    });
    await new Promise((done) => setTimeout(done, LEVEL_MS));
    end();
    try {
      if (samples.length < 10)
        throw new Refused('no_data', { message: 'Not enough IMU data. Check the cable of the control board.' });
      await api.calibrate({ tilt: tiltOf(samples) });
      setSaved(true);
    } catch (error) {
      setWrong(
        error instanceof Refused && error.code === 'outside_limits'
          ? 'The robot moved or is not level. Place it on a level floor and try again.'
          : said(error),
      );
    }
    setBusy(false);
  };
  const limp = state?.status === 'stopped' && isDown(state) && !lost(view);
  return (
    <Box title="Calibrate IMU">
      <p>
        Needed only after the control board was replaced, or when the robot shows a tilt on a level floor. Place the
        robot on a level floor. Stop it and turn off its motors.
      </p>
      {saved && <p role="status">Saved. Takes effect after the programs restart: System, Power.</p>}
      <Mistake>{wrong}</Mistake>
      <div className="acts">
        <Button busy={busy} why={limp ? '' : 'Stop the robot and turn off its motors first'} act={() => void measure()}>
          {busy ? 'Calibrating...' : 'Calibrate'}
        </Button>
        {saved && <Open to="/settings/system">Open System</Open>}
      </div>
    </Box>
  );
}
