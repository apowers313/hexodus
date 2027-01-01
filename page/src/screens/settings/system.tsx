// System: its software, its Wi-Fi and its power.
import { type SubmitEvent, useState } from 'react';
import type { Origin, UpdateStatus, WifiList } from '../../contract/http.ts';
import { api, Refused } from '../../robot/api.ts';
import { sentence } from '../../robot/words.ts';
import { useApp } from '../../ui/app.ts';
import { said, useAsked } from '../../ui/asked.ts';
import { Button } from '../../ui/buttons.tsx';
import { Box, Mistake } from '../../ui/form.tsx';
import { Facts, FarEnd } from '../../ui/table.tsx';
import { timeText } from '../home.tsx';
import { listed, NOTHING, type Wanted, wifiMistake, WifiChoice } from '../wifi.tsx';
import { RestartButton, whyNotNow } from './restart.tsx';

export const SystemGroup = () => (
  <>
    <Software />
    <Wifi />
    <Power />
  </>
);

// ---------------------------------------------------------------- software

const STEP = { fetching: 20, checking: 45, starting: 70, on_trial: 90 };
export const askUpdate = () => api.update();
export const newer = (status: UpdateStatus | undefined) =>
  status?.newest && status.newest.version !== status.running ? status.newest : undefined;
/** Who built a release, in one plain line. */
const from = (origin: Origin | undefined) => {
  if (!origin) return 'Unknown';
  const day = origin.time ? `, ${origin.time.slice(0, 10)}` : '';
  if (!origin.signed) return `Unsigned. Installed by ${origin.by ?? 'somebody'}${day}`;
  return `Signed. Built by GitHub from ${origin.repository}, commit ${origin.commit?.slice(0, 7)}${day}`;
};
function Software() {
  const app = useApp();
  const { live, confirm } = app;
  const [status, again, wrong] = useAsked<UpdateStatus>(askUpdate, 2000);
  const [looked, setLooked] = useState(false);
  const [looking, setLooking] = useState(false);
  const [wanted, setWanted] = useState('');
  const act = (job: () => ReturnType<typeof api.goBack>, to: string) => {
    setWanted(to);
    void job()
      .then((r) => {
        if (!r.ok) live.note(r.message ?? "Couldn't start the update.");
      }, (e: unknown) => live.note(said(e)))
      .finally(again); // prettier-ignore
  };
  if (!status) return <Box title="Software"><p>{wrong || 'Loading...'}</p></Box>; // prettier-ignore
  const { running, previous, last, doing, step, trial } = status;
  if (doing === 'install' || doing === 'go_back' || trial) {
    const to = trial ?? wanted;
    return (
      <Box title="Software">
        <Facts list={[['Installed', running], ...(to ? [['Installing', to] as const] : [])]} />
        <div className="acts">
          <b>Don't turn off the robot.</b>
          <progress aria-label={`Installing ${to}`} max={100} value={STEP[step ?? 'fetching']} />
        </div>
      </Box>
    );
  }
  const look = () => {
    setLooking(true);
    setLooked(true);
    void api.updateCheck()
      .then((r) => {
        if (!r.ok) live.note(r.message ?? "Couldn't check for updates. Try again.");
      }, (e: unknown) => live.note(said(e)))
      .finally(() => {
        setLooking(false);
        again();
      }); // prettier-ignore
  };
  // the robot accepts the request at once and tells later what came of it
  const searching = looking || doing === 'check';
  const check = last?.action === 'check' && !searching ? last : undefined;
  const put = last?.action === 'install' || last?.action === 'go_back' ? last : undefined;
  const newest = newer(status);
  const why = newest && newest.host > status.host ? 'Update the host system first' : whyNotNow(app);
  const text = "The robot can't move for a few minutes. Don't turn off the robot.";
  return (
    <Box title="Software">
      {newest?.notes && <p>{newest.notes}</p>}
      <Facts
        list={[
          ['Installed', running],
          ['From', from(status.origin)],
          ['Available', newest ? newest.version : check?.ok ? 'Up to date' : undefined],
          ...(newest ? [['Update from', from(newest.origin)] as const] : []),
          // where the system on the card is from: its row belongs here
          ...(check?.time ? [['Last checked', timeText(Date.parse(check.time))] as const] : []),
        ]}
      />
      {looked && check && !check.ok && <Mistake>{sentence(check)}</Mistake>}
      {put && !put.ok && <Mistake>{`Update failed. ${sentence(put)} ${running} is running again.`}</Mistake>}
      {newest && newest.host > status.host && <p>Run the host script first. The guide says how.</p>}
      <div className="acts">
        {newest && (
          <Button look="main" why={why} act={(el) =>
              confirm(el, { title: `Update to ${newest.version}?`, text, yes: 'Update' }, () =>
                act(() => api.install(newest.version), newest.version),
              )
            }>
            Update...
          </Button>
        )}
        <Button busy={searching} act={look}>
          {searching ? 'Checking...' : 'Check for updates'}
        </Button>
        {previous && previous !== running && (
          <FarEnd>
            <Button why={whyNotNow(app)} act={(el) =>
                confirm(el, { title: `Go back to ${previous}?`, text, yes: 'Go back' }, () => act(api.goBack, previous))
              }>{`Go back to ${previous}...`}</Button>
          </FarEnd>
        )}
      </div>
    </Box>
  ); // prettier-ignore
}

// ---------------------------------------------------------------- Wi-Fi

const askWifi = () => api.wifi();
const askComputer = () => api.computer();
function Wifi() {
  const app = useApp();
  const [list, again, unread] = useAsked<WifiList>(askWifi);
  const [computer, askAgain] = useAsked(askComputer, 30_000);
  const [seen, setSeen] = useState<WifiList>();
  const [wanted, setWanted] = useState<Wanted>(NOTHING);
  const [wrong, setWrong] = useState('');
  const [joined, setJoined] = useState('');
  const [busy, setBusy] = useState(false);
  const looking = list === seen && !unread;
  const now = joined || computer?.network?.name;
  const send = async (e: SubmitEvent) => {
    e.preventDefault();
    const mistake = wifiMistake(wanted);
    setWrong(mistake);
    if (mistake) return;
    setBusy(true);
    try {
      const body = listed(wanted);
      await api.joinWifi(body);
      setJoined(body.network);
      setWanted(NOTHING);
      askAgain();
    } catch (error) {
      setWrong(
        error instanceof Refused && error.code === 'no_answer'
          ? 'The robot is not responding here any more. If its display shows a new address, open that.'
          : said(error),
      );
    }
    setBusy(false);
  };
  if (!list?.card)
    return (
      <Box title="Wi-Fi">
        <p role="status">
          {list ? "This robot's computer has no Wi-Fi. It needs its cable." : unread || 'Scanning for networks...'}
        </p>
      </Box>
    );
  const chosen = wanted.network !== '' && wanted.network !== now;
  return (
    <section className="box" aria-label="Wi-Fi">
      <h2>Wi-Fi</h2>
      <form onSubmit={(e) => void send(e)}>
        <WifiChoice
          networks={list.networks}
          now={now}
          wanted={wanted}
          want={(next) => {
            setWanted(next);
            setWrong('');
          }}
          wrong={wrong}
        />
        {joined && <p role="status">Connected to &quot;{joined}&quot;. You can unplug the cable.</p>}
        {chosen && (
          <p>
            The robot leaves its Wi-Fi while it joins another. This takes up to 1 min.
            {list.kept_when_opened &&
              ' It keeps the new one after you open this website through it. Until then, turning the robot off and on brings back the earlier one.'}
          </p>
        )}
        <div className="acts">
          <Button submit look="main" busy={busy} why={chosen ? whyNotNow(app) : 'Choose another network first'}>
            {busy ? 'Joining...' : 'Join'}
          </Button>
          <Button
            busy={looking}
            act={() => {
              setSeen(list);
              again();
            }}
          >
            {looking ? 'Scanning...' : 'Scan again'}
          </Button>
          {/* "Forget..." for a known Wi-Fi belongs here, at the far end: <FarEnd> */}
        </div>
      </form>
    </section>
  );
}

// ---------------------------------------------------------------- power

function Power() {
  const app = useApp();
  const { live, confirm } = app;
  const [off, setOff] = useState(false);
  const shutDown = () =>
    void api.powerOff().then(
      (r) => (r.ok ? setOff(true) : live.note(r.message ?? "Couldn't shut down. Try again.")),
      (e: unknown) => live.note(said(e)),
    );
  return (
    <Box title="Power">
      {off ? (
        <p role="status">The computer is off. You can now turn off the power switch.</p>
      ) : (
        <div className="acts">
          <RestartButton />
          <FarEnd>
            <Button look="danger" why={whyNotNow(app)} act={(el) =>
                confirm(el, { title: 'Shut down?', text: 'To turn the robot on again, use its power switch.', yes: 'Shut down', danger: true }, shutDown)
              }>
              Shut down...
            </Button>
          </FarEnd>
        </div>
      )}
    </Box>
  ); // prettier-ignore
}
