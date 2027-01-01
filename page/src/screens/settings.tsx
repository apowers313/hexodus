// Settings: what belongs to the whole robot, to signing in, and to this computer. The page shows limits and never changes one.
import { type SubmitEvent, type ReactNode, useCallback, useEffect, useState } from 'react';
import type { CheckReport, Origin, SettingsReport, UpdateStatus, WifiList } from '../contract/http.ts';
import type { State } from '../contract/live.out.ts';
import { api, Refused } from '../robot/api.ts';
import { deg, isDown, lost, numbered, sentence, tiltOf, upper } from '../robot/words.ts';
import { type App, useApp } from '../ui/app.ts';
import { PostureSwitch, TakeButton } from '../ui/banner.tsx';
import { Button, Mark, Seg, Switch } from '../ui/buttons.tsx';
import { DRIVING, kept, type Look, look, setLook } from '../ui/look.ts';
import { setSound, soundOn } from '../ui/sound.ts';
import { Sign } from '../ui/signs.tsx';
import { Facts, FarEnd, Table } from '../ui/table.tsx';
import { temps } from '../ui/temp.tsx';
import { CheckServos } from './check-servos.tsx';
import { Install } from './install.tsx';
import { AboutStop } from './sign-in.tsx';
import { Sounds } from './sounds.tsx';
import { listed, type Wanted, wifiMistake, WifiChoice } from './wifi.tsx';
import { timeText } from './home.tsx';
import './settings.css';

export const said = (error: unknown) => (error instanceof Refused ? error.message : "That didn't work. Try again.");

/** Asks once when shown, again every `ms`, and when told to. */
export function useAsked<T>(ask: () => Promise<T>, ms?: number): [T | undefined, () => void, string] {
  const [value, setValue] = useState<T>();
  const [wrong, setWrong] = useState('');
  const load = useCallback(() => {
    ask().then(
      (v) => {
        setValue(v);
        setWrong('');
      },
      (e: unknown) => setWrong(said(e)),
    );
  }, [ask]);
  useEffect(() => {
    load();
    const timer = ms === undefined ? undefined : setInterval(load, ms);
    return () => clearInterval(timer);
  }, [load, ms]);
  return [value, load, wrong];
}

/** The robot refuses these while a motor is on. */
export const mayRestart = ({ state }: App) =>
  state !== undefined && state.cannot.lock === undefined && (isDown(state) || state.supply === 'off');
export function LieFirst() {
  const app = useApp();
  const { state, view } = app;
  if (!state) return null;
  return (
    <>
      <p>The robot must lie with its motors off.</p>
      {isDown(state) || view.stopping ? null : view.inControl || !state.holder || state.status === 'stopped' ? (
        <PostureSwitch />
      ) : (
        <TakeButton />
      )}
    </>
  );
}
export function RestartButton({ look, accepted }: { look?: string; accepted?: () => void }) {
  const { live, view } = useApp();
  const [busy, setBusy] = useState(false);
  // the connection goes and comes back when the programs restart
  const gone = lost(view);
  const [went, setWent] = useState(false);
  if (busy && gone && !went) setWent(true);
  if (busy && went && !gone) {
    setBusy(false);
    setWent(false);
  }
  useEffect(() => {
    if (!busy) return;
    const timer = setTimeout(() => setBusy(false), 60_000);
    return () => clearTimeout(timer);
  }, [busy]);
  return (
    <Button look={look} busy={busy} act={() => {
        setBusy(true);
        api.restart().then(
          (r) => {
            if (!r.ok) {
              setBusy(false);
              live.note(r.message ?? "The programs didn't restart. Try again.");
            } else accepted?.();
          },
          (e: unknown) => {
            setBusy(false);
            live.note(said(e));
          },
        );
      }}>
      {busy ? 'Restarting...' : 'Restart programs'}
    </Button>
  ); // prettier-ignore
}

// ---------------------------------------------------------------- system check

const SERIOUS = new Set(['guard', 'board', 'joints', 'settings', 'motion', 'battery', 'storage']);
const WHERE: Record<string, string> = {
  joints: '/servos',
  settings: '/settings/robot',
  calibration: '/settings/level',
  release: '/settings/update',
  host: '/settings/update',
};
const askCheck = () => api.check();
function Check() {
  const app = useApp();
  const { info, state, live, confirm, go } = app;
  const [report, again, wrong] = useAsked<CheckReport>(askCheck);
  const [seen, setSeen] = useState<CheckReport>();
  const [off, setOff] = useState(false);
  const checking = report === seen && !wrong;
  const mistaken = state?.warnings.some((w) => w.code === 'settings_refused') === true;
  const start = () => {
    setSeen(report);
    again();
  };
  const bad = report?.items.filter((i) => i.ok === false).length ?? 0;
  const at = report && timeText(report.time ? Date.parse(report.time) : app.history.timeOf(report.now));
  const to = (name: string) =>
    name === 'sensor_scan'
      ? '/lidar'
      : name.startsWith('sensor_')
        ? info.sensors.find((s) => `sensor_${s.name}` === name)?.kinds.includes('color')
          ? '/camera'
          : `/sensors/${name.slice(7)}`
        : WHERE[name];
  if (off) return <><h1>Computer is off</h1><p>Now use the power switch.</p></>; // prettier-ignore
  return (
    <>
      <h1>System check</h1>
      <p role="status">{checking ? 'Checking...' : wrong || (bad ? `${bad} ${bad > 1 ? 'problems' : 'problem'} found at ${at}.` : `No problems found at ${at}.`)}</p>
      <div className="two">
        <Button look={mistaken ? '' : 'main'} busy={checking} act={start}>
          {checking ? 'Checking...' : 'Check system'}
        </Button>
        {state && mayRestart(app) && (
          <>
            <RestartButton look={mistaken ? 'main' : ''} />
            <FarEnd><Button look="danger" act={(el) =>
                confirm(el, { title: "Shut down the robot's computer?", text: 'To start it again, use the power switch.', yes: 'Shut down' }, () =>
                  void api.powerOff().then((r) => (r.ok ? setOff(true) : live.note(r.message ?? "It didn't shut down.")), (e: unknown) => live.note(said(e))),
                )
              }>
              Shut down...
            </Button></FarEnd>
          </>
        )}
      </div>
      {report && (
        <div className="lines">
          {report.items.map((item) => {
            const link = to(item.name);
            const inner = (
              <>
                <span>{item.title}</span>
                {item.ok === false && <Mark level={SERIOUS.has(item.name) ? 'warning' : 'caution'} />}
                {item.ok !== false && <span>{temps(item.text.replace(/\.$/, ''))}</span>}
                {item.ok === true && <Sign name="check" />}
                {item.ok === false && <span className="hint">{temps(`${item.text} ${item.fix ?? ''}`)}</span>}
              </>
            );
            return link ? (
              <button type="button" className="line" key={item.name} onClick={() => go(link)}>
                {inner}
              </button>
            ) : (
              <div className="line" key={item.name}>
                {inner}
              </div>
            );
          })}
        </div>
      )}
    </>
  ); // prettier-ignore
}

// ---------------------------------------------------------------- the tilt sensor: what is level

const LEVEL_MS = 2000;
function Level() {
  const { state, live, view, go } = useApp();
  const [busy, setBusy] = useState(false);
  const [wrong, setWrong] = useState('');
  const [saved, setSaved] = useState(false);
  const measure = async () => {
    setBusy(true);
    setWrong('');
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
        throw new Refused('no_data', {
          message: "The tilt sensor doesn't send enough. Check the cable of the control board.",
        });
      await api.calibrate({ tilt: tiltOf(samples) });
      setSaved(true);
    } catch (error) {
      setWrong(
        error instanceof Refused && error.code === 'outside_limits'
          ? "The robot moved or isn't level. Lay it down on level ground and try again."
          : said(error),
      );
    }
    setBusy(false);
  };
  const limp = state?.status === 'stopped' && isDown(state) && !lost(view);
  return (
    <>
      <h1>Tilt sensor</h1>
      <p>
        The robot works without this. After the control board was replaced, or when Home shows a tilt on level ground,
        the robot can measure again what is level.
      </p>
      {saved ? (
        <>
          <p role="status">Level is saved. The robot uses it after its programs restart.</p>
          <RestartButton look="main" accepted={() => go('/')} />
        </>
      ) : (
        <>
          <p>Lay the robot on level ground, press Stop, and turn off its motors.</p>
          {wrong && (
            <p className="err" role="alert">
              {wrong}
            </p>
          )}
          <Button
            look="main"
            busy={busy}
            why={limp ? '' : 'Only while it is stopped with its motors off'}
            act={() => void measure()}
          >
            {busy ? 'Measuring...' : 'Set level'}
          </Button>
        </>
      )}
    </>
  );
}

// ---------------------------------------------------------------- safety rules and limits

function Rules() {
  const { info } = useApp();
  const heat = info.joints.flatMap((j) => (j.temperature && !j.direct ? [j.temperature] : []))[0];
  const armHeat = info.joints
    .flatMap((j) => (j.temperature && j.direct ? [j.temperature] : []))
    .sort((a, b) => a[1] - b[1])[0];
  const b = info.battery;
  const rule = (when: string, does: string, limit?: number) => ({ when, does, limit });
  const speed = info.max_speed;
  return (
    <>
      <h1>Safety rules</h1>
      <p>The robot does these by itself. They can't be switched off here.</p>
      <Table
        label="Safety rules"
        columns={[
          { head: 'Condition', of: (r) => temps(r.when, r.limit) },
          { head: 'Response', of: (r) => r.does },
        ]}
        rows={[
          rule('No command for 0.5 s', 'Stands still'),
          rule(`Nobody in control for ${info.lie_down_after} s`, 'Lies down'),
          ...(b?.warning !== undefined ? [rule(`Battery under ${b.warning}%`, 'Warns')] : []),
          ...(b ? [rule(`Battery under ${b.refuse_walk.toFixed(1)} V`, 'No walking')] : []),
          ...(b ? [rule(`Battery under ${b.lie_down.toFixed(1)} V`, 'Lies down')] : []),
          ...(heat ? [rule(`A leg servo at ${heat[0]} C`, 'No walking', heat[1])] : []),
          ...(heat ? [rule(`A leg servo at ${heat[1]} C`, 'Lies down', heat[1])] : []),
          ...(armHeat ? [rule(`An arm servo at ${armHeat[1]} C`, 'Rests the arm, then lies down', armHeat[1])] : []),
          rule(`Tilted past ${deg(info.max_tilt)} deg`, 'Stops'),
          rule('A joint is blocked', 'Stops'),
          rule("A servo doesn't respond", 'Stops'),
          ...(info.actions.includes('walk') ? [rule('The walking program fails', 'Stops')] : []),
        ]}
        keyOf={(r) => r.when}
      />
      <h2>Limits</h2>
      <p>
        These are set in the robot's settings file: see Robot settings. Limits can be made tighter there, never looser.
        The time before it lies down is set on the page Robot settings.
      </p>
      {speed && (
        <Facts
          list={[
            ['Top walking speed', `${speed[0].toFixed(2)} m/s`],
            ['Top speed sideways', `${speed[1].toFixed(2)} m/s`],
            ['Top turning speed', `${deg(speed[2])} deg/s`],
          ]}
        />
      )}
      <details>
        <summary>How far each joint moves</summary>
        <Table
          label="How far each joint moves"
          columns={[
            { head: 'Joint', of: numbered },
            { head: 'From (deg)', number: true, of: (j) => deg(j.limits[0]) },
            { head: 'To (deg)', number: true, of: (j) => deg(j.limits[1]) },
          ]}
          rows={info.joints}
          keyOf={(j) => j.name}
        />
      </details>
    </>
  );
}

// ---------------------------------------------------------------- the robot's settings, to read

const askSettings = () => api.settings();
/** It warns, and limits nothing. */
function BatteryWarning({ now, next, saved }: { now: number; next: number; saved: () => void }) {
  const app = useApp();
  const [text, setText] = useState<string>();
  const [wrong, setWrong] = useState('');
  const save = (e: SubmitEvent) => {
    e.preventDefault();
    const percent = Number(text ?? next);
    if (!Number.isInteger(percent) || percent < 5 || percent > 50) {
      setWrong('Enter a whole number from 5 to 50.');
      return;
    }
    setWrong('');
    api.batteryWarning(percent).then(
      () => {
        setText(undefined);
        saved();
      },
      (error: unknown) => setWrong(said(error)),
    );
  };
  return (
    <form onSubmit={save} noValidate>
      <label>
        Warn when the battery is below (%)
        <input
          type="number"
          min={5}
          max={50}
          step={1}
          inputMode="numeric"
          value={text ?? String(next)}
          aria-describedby="battery-rule"
          onChange={(e) => setText(e.target.value)}
        />
      </label>
      <p id="battery-rule">5 to 50. The robot protects its battery by itself, whatever stands here.</p>
      {wrong && (
        <p className="err" role="alert">
          {wrong}
        </p>
      )}
      {next !== now && (
        <p role="status">
          Saved: {next}%. Until the programs restart, the robot warns below {now}%.
        </p>
      )}
      <div className="two">
        <Button submit look="main">
          Save
        </Button>
        {next !== now && mayRestart(app) && <RestartButton />}
      </div>
      {next !== now && !mayRestart(app) && <LieFirst />}
    </form>
  );
}
/** Counts at once: neither the programs nor the robot start again. */
function LieDownAfter() {
  const { info, setLieDownAfter } = useApp();
  const [text, setText] = useState<string>();
  const [told, setTold] = useState<{ text: string; ok: boolean }>();
  const save = (e: SubmitEvent) => {
    e.preventDefault();
    const seconds = Number(text ?? info.lie_down_after);
    if (!(seconds >= 10 && seconds <= 600)) {
      setTold({ text: 'Enter a number from 10 to 600.', ok: false });
      return;
    }
    setLieDownAfter(seconds).then(
      () => {
        setText(undefined);
        setTold({ text: `Saved. The robot now lies down after ${seconds} s.`, ok: true });
      },
      (error: unknown) => setTold({ text: said(error), ok: false }),
    );
  };
  return (
    <form onSubmit={save} noValidate>
      <label>
        Lie down when nobody is in control for (seconds)
        <input
          type="number"
          min={10}
          max={600}
          inputMode="decimal"
          value={text ?? String(info.lie_down_after)}
          aria-describedby="alone-rule"
          onChange={(e) => setText(e.target.value)}
        />
      </label>
      <p id="alone-rule">
        10 to 600. The motors get warm while the robot stands. It plays a few notes 2 seconds before it lies down.
      </p>
      {told && (
        <p className={told.ok ? undefined : 'err'} role={told.ok ? 'status' : 'alert'}>
          {told.text}
        </p>
      )}
      <div className="two">
        <Button submit look="main">
          Save
        </Button>
      </div>
    </form>
  );
}
/** A text of the file without its quotes. */
const bare = (value: string) => value.replace(/^"(.*)"$/, '$1');
function RobotSettings() {
  const [report, again, wrong] = useAsked<SettingsReport>(askSettings);
  const [changed, setChanged] = useState<'all' | 'changed'>('all');
  const { info } = useApp();
  const rows =
    report?.values.filter((v) => changed === 'all' || (v.default !== undefined && v.value !== v.default)) ?? [];
  return (
    <>
      <h1>Robot settings</h1>
      {wrong && <p className="err">{wrong}</p>}
      {[...(report?.mistakes ?? []), ...(report?.ignored ?? [])].map((m) => (
        <div className="answer no" key={`${m.file} ${m.line} ${m.path}`}>
          <b>
            {m.file}
            {m.line !== undefined && `, line ${m.line}`}
          </b>
          <p>
            {m.path && `${m.path}: `}
            {m.reason}
            {m.allowed && ` Allowed: ${m.allowed}.`}
          </p>
        </div>
      ))}
      {(report?.mistakes.length ?? 0) > 0 && (
        <p>The robot uses the last good settings and doesn't move. Correct the file, then restart the programs.</p>
      )}
      {(report?.ignored.length ?? 0) > 0 && <p>An entry with a mistake isn't used. The robot moves without it.</p>}
      {report && info.battery?.warning !== undefined && (
        <BatteryWarning now={info.battery.warning} next={report.battery_warning} saved={again} />
      )}
      <LieDownAfter />
      <Display />
      <details>
        <summary>All settings in the robot's settings file</summary>
        <p>They are changed in the file /etc/rospider/robot.toml on the robot. Restart the programs after a change.</p>
        <Seg
          label="Show"
          now={changed}
          choose={setChanged}
          list={[
            { value: 'all', text: 'All' },
            { value: 'changed', text: 'Changed' },
          ]}
        />
        {report && rows.length === 0 && <p>Every setting has its default value</p>}
        {report && rows.length > 0 && (
          <Table
            label="Settings file"
            columns={[
              {
                head: 'Name',
                of: (v) => (
                  <code title={[v.text, v.range && `Range: ${v.range}.`].filter(Boolean).join(' ')}>{v.path}</code>
                ),
              },
              { head: 'Value', number: true, of: (v) => bare(v.value) },
              { head: 'Unit', of: (v) => v.unit },
              { head: 'Default', number: true, of: (v) => (v.default === undefined ? '' : bare(v.default)) },
              { head: 'Source', of: (v) => v.origin },
            ]}
            rows={rows}
            keyOf={(v) => v.path}
          />
        )}
      </details>
    </>
  );
}

function Display() {
  const { live } = useApp();
  const [text, setText] = useState('');
  const [wrong, setWrong] = useState('');
  return (
    <>
      <h2>Robot display</h2>
      <p id="display-rule">Shown for 1 minute in place of the name and address. Up to 18 ASCII characters.</p>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          const plain = /^[ -~]+$/.test(text);
          setWrong(plain ? '' : 'Use ASCII characters only.');
          if (!plain) return;
          api.display({ text, seconds: 60 }).then(
            () => live.note('Sent to the display'),
            (error: unknown) => setWrong(said(error)),
          );
        }}
      >
        <label>
          Text
          <input
            value={text}
            maxLength={18}
            aria-describedby="display-rule"
            onChange={(e) => setText(e.target.value)}
          />
        </label>
        {wrong && (
          <p className="err" role="alert">
            {wrong}
          </p>
        )}
        <Button submit look="main">
          Show text
        </Button>
      </form>
    </>
  );
}

// ---------------------------------------------------------------- update

const STEP = { fetching: 20, checking: 45, starting: 70, on_trial: 90 };
const askUpdate = () => api.update();
/** Who built a release, in one plain line. */
const from = (origin: Origin | undefined) => {
  if (!origin) return 'Not recorded';
  const day = origin.time ? `, ${origin.time.slice(0, 10)}` : '';
  if (!origin.signed) return `Not signed. Put on by ${origin.by ?? 'somebody'}${day}`;
  return `Signed. Built by GitHub from ${origin.repository}, commit ${origin.commit?.slice(0, 7)}${day}`;
};
function Update() {
  const app = useApp();
  const { live, confirm } = app;
  const [status, again, wrong] = useAsked<UpdateStatus>(askUpdate, 2000);
  const [looked, setLooked] = useState(false);
  const [looking, setLooking] = useState(false);
  const [wanted, setWanted] = useState('');
  const may = mayRestart(app);
  const act = (job: () => ReturnType<typeof api.goBack>, to: string) => {
    setWanted(to);
    void job()
      .then((r) => {
        if (!r.ok) live.note(r.message ?? 'The robot refused the update.');
      }, (e: unknown) => live.note(said(e)))
      .finally(again); // prettier-ignore
  };
  if (!status) return <><h1>Update</h1><p>{wrong || 'Asking the robot...'}</p></>; // prettier-ignore
  const { running, newest, previous, last, doing, step, trial } = status;
  if (doing === 'install' || doing === 'go_back' || trial)
    return (
      <>
        <h1>Updating{(trial ?? wanted) && ` to ${trial ?? wanted}`}</h1>
        <progress max={100} value={STEP[step ?? 'fetching']} />
        <p>This takes a few minutes. The page reconnects by itself. Don't turn off the robot.</p>
      </>
    );
  const look = () => {
    setLooking(true);
    setLooked(true);
    void api.updateCheck()
      .then((r) => {
        if (!r.ok) live.note(r.message ?? "Couldn't look for an update.");
      }, (e: unknown) => live.note(said(e)))
      .finally(() => {
        setLooking(false);
        again();
      }); // prettier-ignore
  };
  // the robot accepts the request at once and tells later what came of it
  const searching = looking || doing === 'check';
  const failed = looked && !searching && last?.action === 'check' && !last.ok;
  const found = looked && !searching && last?.action === 'check' && last.ok;
  const goBack = previous && previous !== running && may && (
    <Button
      act={(el) =>
        confirm(
          el,
          { title: `Go back to ${previous}?`, text: "The robot can't move for a few minutes.", yes: 'Go back' },
          () => act(api.goBack, previous),
        )
      }
    >{`Go back to ${previous}...`}</Button>
  );
  const update = newest && (
    <Button
      look="main"
      act={(el) =>
        confirm(
          el,
          { title: `Update to ${newest.version}?`, text: "The robot can't move for a few minutes.", yes: 'Update' },
          () => act(() => api.install(newest.version), newest.version),
        )
      }
    >
      Update...
    </Button>
  );
  const lookButton = (
    <Button look={newest ? '' : 'main'} busy={searching} act={look}>
      {searching ? 'Looking...' : 'Look for update'}
    </Button>
  );
  const installed = last && (last.action === 'install' || last.action === 'go_back') ? last : undefined;
  if (installed && !installed.ok)
    return (
      <>
        <h1>Update failed</h1>
        <p>{sentence(installed)}</p>
        <p>The robot runs {running} again.</p>
        {may ? (
          <div className="two">
            {update ?? lookButton}
            <a className="b" href="/api/v1/logs" download>
              <b>Download logs</b>
            </a>
          </div>
        ) : (
          <LieFirst />
        )}
      </>
    );
  if (newest && newest.version !== running)
    return (
      <>
        <h1>Version {newest.version} is available</h1>
        {newest.notes && <p>{newest.notes}</p>}
        <Facts list={[['From', from(newest.origin)]]} />
        <Facts
          list={[
            ['Runs now', running],
            ['From', from(status.origin)],
          ]}
        />
        {newest.host > status.host ? (
          <p>Run the host script first. The guide says how.</p>
        ) : may ? (
          <div className="two">
            {update}
            {goBack}
          </div>
        ) : (
          <LieFirst />
        )}
      </>
    );
  return (
    <>
      <h1>{installed?.version === running ? `Updated to ${running}` : `Version ${running}`}</h1>
      {failed ? (
        <p className="err" role="alert">
          {sentence(last)}
        </p>
      ) : (
        <p>{found ? 'No newer version.' : 'This version runs now.'}</p>
      )}
      <Facts list={[['From', from(status.origin)]]} />
      <div className="two">
        {lookButton}
        {goBack}
      </div>
    </>
  );
}

// ---------------------------------------------------------------- network

const askWifi = () => api.wifi();
function Network() {
  const app = useApp();
  const [list, again, unread] = useAsked<WifiList>(askWifi);
  const [seen, setSeen] = useState<WifiList>();
  const [wanted, setWanted] = useState<Wanted>({ network: '', other: '', password: '' });
  const [wrong, setWrong] = useState('');
  const [joined, setJoined] = useState('');
  const [busy, setBusy] = useState(false);
  const looking = list === seen && !unread;
  const send = async (e: SubmitEvent) => {
    e.preventDefault();
    if (busy) return;
    const mistake = wifiMistake(wanted);
    setWrong(mistake);
    if (mistake) return;
    setBusy(true);
    setJoined('');
    try {
      const body = listed(wanted);
      await api.joinWifi(body);
      setJoined(body.network);
      setWanted({ network: '', other: '', password: '' });
    } catch (error) {
      setWrong(
        error instanceof Refused && error.code === 'no_answer'
          ? "The robot doesn't answer here any more. If its display shows a new address, open that."
          : said(error),
      );
    }
    setBusy(false);
  };
  return (
    <>
      <h1>Network</h1>
      {!list && <p role="status">{unread || 'Looking for Wi-Fi networks...'}</p>}
      {list && !list.card && <p>This robot&apos;s computer has no Wi-Fi. It needs its cable.</p>}
      {joined && <p role="status">The robot is on &quot;{joined}&quot;. You can pull the cable now.</p>}
      {list?.card && (
        <form onSubmit={(e) => void send(e)}>
          <WifiChoice networks={list.networks} wanted={wanted} want={setWanted} />
          <p>The robot leaves the Wi-Fi it is in while it tries another one. That takes up to a minute.</p>
          {list.kept_when_opened && (
            <p>
              It keeps the new Wi-Fi once you have opened this page through it; until then, switching the robot off and
              on brings back the earlier one.
            </p>
          )}
          {wrong && (
            <p className="err" role="alert">
              {wrong}
            </p>
          )}
          <div className="two">
            {mayRestart(app) && (
              <Button submit look="main" busy={busy}>
                {busy ? 'Joining...' : 'Join'}
              </Button>
            )}
            <Button
              busy={looking}
              act={() => {
                setSeen(list);
                again();
              }}
            >
              {looking ? 'Looking...' : 'Look again'}
            </Button>
          </div>
          {!mayRestart(app) && <LieFirst />}
        </form>
      )}
    </>
  );
}

// ---------------------------------------------------------------- password and keys

function Password() {
  const { live } = useApp();
  const [old, setOld] = useState('');
  const [next, setNext] = useState('');
  const [show, setShow] = useState(false);
  const [wrong, setWrong] = useState('');
  const [busy, setBusy] = useState(false);
  const send = async (e: SubmitEvent) => {
    e.preventDefault();
    if (busy) return;
    if (!old) {
      setWrong('Enter the current password.');
      return;
    }
    if (next.length < 15) {
      setWrong('Use at least 15 characters.');
      return;
    }
    setBusy(true);
    try {
      await api.password({ current: old, new: next });
      setWrong('');
      setOld('');
      setNext('');
      setShow(false);
      live.note('Password changed');
    } catch (error) {
      setWrong(
        error instanceof Refused && error.code === 'not_signed_in' ? 'The current password is wrong.' : said(error),
      );
    }
    setBusy(false);
  };
  const type = show ? 'text' : 'password';
  return (
    <>
      <h1>Password</h1>
      <form onSubmit={(e) => void send(e)}>
        <input name="username" autoComplete="username" defaultValue="robot" hidden />
        <label>
          Current password
          <input type={type} autoComplete="current-password" value={old} onChange={(e) => setOld(e.target.value)} />
        </label>
        <label>
          New password
          <span className="pw">
            <input
              type={type}
              autoComplete="new-password"
              value={next}
              aria-describedby="rule"
              onChange={(e) => setNext(e.target.value)}
            />
            <button type="button" className="b" onClick={() => setShow(!show)}>
              <b>{show ? 'Hide' : 'Show'}</b>
            </button>
          </span>
        </label>
        <p id="rule">At least 15 characters. Signs out all your other computers.</p>
        {wrong && (
          <p className="err" role="alert">
            {wrong}
          </p>
        )}
        <Button submit look="main" busy={busy}>
          Change password
        </Button>
      </form>
    </>
  );
}
const askSession = () => api.session();
function Key() {
  const { live, confirm } = useApp();
  const [session, again] = useAsked(askSession);
  const [key, setKey] = useState('');
  if (key)
    return (
      <>
        <h1>New program key</h1>
        <p>Copy it now. It won't be shown again.</p>
        <code className="key">{key}</code>
        <div className="two">
          <Button look="main" act={() => {
              // without https a browser has no clipboard; the key can be marked and copied by hand
              const { clipboard } = navigator as { clipboard?: Clipboard };
              if (clipboard) void clipboard.writeText(key).then(() => live.note('Copied'), () => live.note('Mark the key and copy it'));
              else live.note('Mark the key and copy it');
            }}>
            Copy
          </Button>
          <Button act={() => {
              setKey('');
              again();
            }}>
            Done
          </Button>
        </div>
      </>
    ); // prettier-ignore
  const make = () => void api.programKey().then(setKey, (e: unknown) => live.note(said(e)));
  const set = session?.program_key === true;
  return (
    <>
      <h1>Program key</h1>
      <p>Your programs sign in to the robot with this key.</p>
      <Facts
        list={[
          ['Programs', session && (set ? 'Key set' : 'No key yet')],
          ['Assistant', session && (session.assistant ? 'Key set' : 'No key yet')],
        ]}
      />
      <p className="soft">The assistant's key is named in the setup file on the robot's card.</p>
      <div>
        {set ? (
          <Button
            act={(el) =>
              confirm(
                el,
                {
                  title: 'Make a new key?',
                  text: "Programs with the old key can't sign in any more.",
                  yes: 'Make new key',
                },
                make,
              )
            }
          >
            Make new key...
          </Button>
        ) : (
          <Button look="main" act={make}>
            Make new key
          </Button>
        )}
      </div>
    </>
  );
}

// ---------------------------------------------------------------- this computer, logs

const DRIVES = [
  ['controls', 'Drive controls'],
  ['walkJoystick', 'Walk joystick'],
  ['armJoysticks', 'Arm joysticks'],
] as const;
function ThisComputer() {
  const { live, view, info } = useApp();
  const [name, setName] = useState<string>();
  const [, draw] = useState(0);
  const [session] = useAsked(askSession);
  const now = look();
  const change = (next: Partial<Look>) => {
    setLook({ ...now, ...next });
    draw((n) => n + 1);
  };
  const shown = name ?? session?.computer ?? view.hello?.name ?? '';
  return (
    <>
      <h1>This computer</h1>
      <form onSubmit={(e) => {
          e.preventDefault();
          if (shown.trim()) void api.computerName(shown.trim()).then(() => live.note('Name saved'), (error: unknown) => live.note(said(error)));
        }}>
        <label>
          Name
          <input value={shown} maxLength={40} onChange={(e) => setName(e.target.value)} aria-describedby="name-rule" />
        </label>
        <p id="name-rule">Your other computers see this name while this one is in control. It counts from the next connection.</p>
        <Button submit look="main">
          Save name
        </Button>
      </form>
      <div className="keys">
        <span>Appearance</span>
        <Seg label="Appearance" now={now.theme} choose={(theme) => change({ theme })} list={[{ value: 'auto', text: 'Auto' }, { value: 'light', text: 'Light' }, { value: 'dark', text: 'Dark' }]} />
      </div>
 {info.actions.includes('walk') && DRIVES.map(([key, title]) => (
        <div className="keys" key={key}>
          <span>{title}</span>
          <Seg label={title} now={kept<string>(key, DRIVING[key])} choose={(value) => { localStorage.setItem(key, value); draw((n) => n + 1); }}
            list={DRIVING[key].map((value: string) => ({ value, text: upper(value) }))} />
        </div>
      ))}
      <Switch label="More contrast" on={now.contrast} set={(contrast) => change({ contrast })} />
      <Switch label="Sound" on={soundOn()} set={(on) => {
          setSound(on);
          draw((n) => n + 1);
        }}
      />
      <Install />
    </>
  ); // prettier-ignore
}
const Logs = () => (
  <>
    <h1>Download logs</h1>
    <p>
      One file with the last 7 days, for finding out why something failed. Passwords, keys and pictures are not in it.
    </p>
    <div>
      <a className="b main" href="/api/v1/logs" download>
        <b>Download logs</b>
      </a>
    </div>
  </>
);
const Stop = () => (
  <>
    <h1>About Stop</h1>
    <AboutStop />
  </>
);

export const TABS: [path: string, name: string, show: () => ReactNode][] = [
  ['check', 'System check', () => <Check />],
  ['servos', 'Check servos', () => <CheckServos />],
  ['rules', 'Safety rules', () => <Rules />],
  ['robot', 'Robot settings', () => <RobotSettings />],
  ['sounds', 'Sounds', () => <Sounds />],
  ['update', 'Update', () => <Update />],
  ['network', 'Network', () => <Network />],
  ['password', 'Password', () => <Password />],
  ['key', 'Program key', () => <Key />],
  ['computer', 'This computer', () => <ThisComputer />],
  ['level', 'Tilt sensor', () => <Level />],
  ['logs', 'Download logs', () => <Logs />],
  ['stop', 'About Stop', () => <Stop />],
];
export function Settings({ tab }: { tab: string }) {
  const app = useApp();
  const { go, state, view, confirm, signOut } = app;
  const now = TABS.find(([path]) => path === tab) ?? TABS[0];
  const [status] = useAsked<UpdateStatus>(askUpdate);
  const news = status?.newest && status.newest.version !== status.running ? status.newest.version : '';
  return (
    <div className="settings">
      <nav aria-label="Settings">
        <div className="lines">
          {TABS.map(([path, name]) => (
            <button type="button" className="line" key={path} aria-current={now?.[0] === path ? 'page' : undefined} onClick={() => go(`/settings/${path}`)}>
              <span>{name}</span>
              {path === 'update' && news && <span>{news}</span>}
            </button>
          ))}
        </div>
        <div>
          <Button act={(el) =>
              view.inControl && state?.posture === 'standing' && !lost(view)
                ? confirm(el, { title: 'Sign out?', text: 'The robot lies down when no computer is in control.', yes: 'Sign out' }, signOut)
                : signOut()
            }>
            Sign out
          </Button>
        </div>
      </nav>
      <section className="job" key={now?.[0]}>
        {now?.[2]()}
      </section>
    </div>
  ); // prettier-ignore
}
