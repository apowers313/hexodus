// Robot: what the owner sets of the robot, its sounds, and its settings file to read.
import type { SettingRow, SettingsReport } from '../../contract/http.ts';
import { api } from '../../robot/api.ts';
import { useApp } from '../../ui/app.ts';
import { useAsked } from '../../ui/asked.ts';
import { Box, Rows, TypedRow } from '../../ui/form.tsx';
import { Table } from '../../ui/table.tsx';
import { Sounds } from './sounds.tsx';

const askSettings = () => api.settings();
const between = (least: number, most: number, whole: boolean) => (text: string) => {
  const value = Number(text);
  if (text && value >= least && value <= most && (!whole || Number.isInteger(value))) return '';
  return `Enter a ${whole ? 'whole ' : ''}number from ${least} to ${most}`;
};

export function RobotGroup() {
  const { info, setLieDownAfter } = useApp();
  const [report, again, wrong] = useAsked<SettingsReport>(askSettings);
  const now = info.battery?.warning;
  const next = report?.battery_warning ?? now;
  return (
    <>
      {report && <Mistakes report={report} />}
      <Box title="Robot">
        <Rows>
          {now !== undefined && (
            <TypedRow
              name="Battery warning"
              type="number"
              inputMode="numeric"
              unit="%"
              value={String(next)}
              hint={
                next === now ? '5 to 50' : `Takes effect after the programs restart. Until then, the robot warns at ${now}%.`
              }
              check={between(5, 50, true)}
              save={(text) => api.batteryWarning(Number(text)).then(again)}
            />
          )}
          <TypedRow
            name="Lie down after"
            type="number"
            inputMode="decimal"
            unit="s"
            value={String(info.lie_down_after)}
            hint="10 to 600. A chime plays 2 s before the robot lies down."
            check={between(10, 600, false)}
            save={(text) => setLieDownAfter(Number(text))}
          />
          <TypedRow
            name="Display text"
            value=""
            maxLength={18}
            hint="Up to 18 characters, shown for 1 min"
            check={(text) => (/^[ -~]+$/.test(text) ? '' : 'Use plain letters, digits and signs')}
            save={(text) => api.display({ text, seconds: 60 })}
            button="Send"
            done="Sent to the display"
          />
        </Rows>
      </Box>
      <Sounds />
      {wrong && <p className="err">{wrong}</p>}
      {report && <SettingsFile rows={shown(report.values)} />}
    </>
  ); // prettier-ignore
}

function Mistakes({ report: { mistakes, ignored } }: { report: SettingsReport }) {
  if (!mistakes.length && !ignored.length) return null;
  return (
    <Box title="Settings file error">
      {[...mistakes, ...ignored].map((m) => (
        <p key={`${m.file} ${m.line} ${m.path}`}>
          <b>
            {m.file}
            {m.line !== undefined && `, line ${m.line}`}
          </b>{' '}
          {m.path && `${m.path}: `}
          {m.reason}
          {m.allowed && ` Allowed: ${m.allowed}.`}
        </p>
      ))}
      {mistakes.length > 0 && (
        <p>Using the last valid settings. The robot won't move. Correct the file, then restart the programs.</p>
      )}
      {ignored.length > 0 && <p>An entry with an error is not used. The robot moves without it.</p>}
    </Box>
  );
}

/** One row of many that are of no use alone: the limits of every joint. */
export function shown(values: SettingRow[]): SettingRow[] {
  const isLimit = (row: SettingRow) => row.path.startsWith('limits.joints.');
  const limits = values.filter(isLimit);
  const [first] = limits;
  if (!first || limits.length < 2) return values;
  const changed = limits.find((row) => row.origin !== 'default') ?? first;
  const one = { ...changed, path: `limits.joints (${limits.length})`, value: '', default: undefined };
  return values.flatMap((row) => (row === first ? [one] : isLimit(row) ? [] : [row]));
}
/** A text of the file without its quotes. */
const bare = (value: string | undefined) => value?.replace(/^"(.*)"$/, '$1');
const SettingsFile = ({ rows }: { rows: SettingRow[] }) => (
  <details className="box wide">
    <summary>Settings file (read only)</summary>
    <Table
      label="Settings file"
      columns={[
        {
          head: 'Name',
          of: (v) => <code title={[v.text, v.range && `Range: ${v.range}.`].filter(Boolean).join(' ')}>{v.path}</code>,
        },
        { head: 'Value', number: true, of: (v) => bare(v.value) },
        { head: 'Unit', of: (v) => v.unit },
        { head: 'Default', number: true, of: (v) => bare(v.default) },
        { head: 'Source', of: (v) => v.origin.replace('/etc/rospider/robot.toml', 'File').replace('the page', 'Website').replace(/^default$/, 'Default') },
      ]}
      rows={rows}
      keyOf={(v) => v.path}
    />
    <p>
      <code>/etc/rospider/robot.toml</code> on the robot. Changes to the file take effect after the programs restart.
    </p>
  </details>
); // prettier-ignore
