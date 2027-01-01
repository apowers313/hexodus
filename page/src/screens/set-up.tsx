// The first setup, while the robot has no password: over a network with the code of the display, or over the robot's own
// Wi-Fi, where being connected is the proof.
import { type ReactNode, type SubmitEvent, useEffect, useState } from 'react';
import type { SetupInfo } from '../contract/http.ts';
import { api, Refused } from '../robot/api.ts';
import { suggest } from '../robot/suggest.ts';
import { Mistake } from '../ui/form.tsx';
import { PasswordField, SHORTEST, tooShort } from '../ui/password.tsx';
import { Sign } from '../ui/signs.tsx';
import { kindOfComputer } from './sign-in.tsx';
import { listed, NOTHING, wifiMistake, WifiChoice } from './wifi.tsx';
import './set-up.css';

const WHY: Record<NonNullable<SetupInfo['failed']>, string> = {
  wrong_password: 'the password of the Wi-Fi seems to be wrong. Type it again.',
  not_found: 'it was not found. Check its name, or bring the robot nearer.',
  no_address: 'the Wi-Fi gave the robot no address. Use another Wi-Fi.',
  failed: 'the Wi-Fi did not let it in. Check its password.',
};

/** `enter` asks the robot again what to show, and takes along what the next screen should say. */
export function SetUp({
  robot,
  way,
  enter,
}: {
  robot: string;
  way: 'code' | 'own_wifi';
  enter: (note?: string) => void;
}) {
  const [info, setInfo] = useState<SetupInfo>();
  const [left, setLeft] = useState(''); // the Wi-Fi for which the robot has left this one
  const own = way === 'own_wifi';
  useEffect(() => {
    if (!own || (info && !left)) return;
    let gone = false; // the robot's Wi-Fi went away, so the next answer is that of a new try
    const look = () => {
      void api.setup().then(
        (now) => {
          if (left && !gone) return;
          setInfo(now);
          setLeft('');
        },
        () => (gone = true),
      );
    };
    if (!left) look();
    const timer = setInterval(look, 2000);
    return () => clearInterval(timer);
  }, [own, info, left]);
  if (left) return <Watch robot={robot} network={left} page={info?.page ?? ''} />;
  if (own && !info)
    return (
      <main className="plain" role="status">
        <p>Connecting...</p>
      </main>
    );
  return <Form key={info?.failed} robot={robot} info={info} enter={enter} left={setLeft} />;
}

function Form(props: {
  robot: string;
  info: SetupInfo | undefined;
  enter: (note?: string) => void;
  left: (network: string) => void;
}) {
  const { robot, info, enter, left } = props;
  const [code, setCode] = useState('');
  const [password, setPassword] = useState('');
  const [kept, setKept] = useState(info?.password_kept === true);
  const [wanted, setWanted] = useState(NOTHING);
  const [wrong, setWrong] = useState(
    info?.failed ? `The robot could not join "${info.network ?? ''}": ${WHY[info.failed]}` : '',
  );
  const [busy, setBusy] = useState(false);
  const mistake = () => {
    if (!info && !code.trim()) return "Enter the code from the robot's display";
    if (!kept && tooShort(password)) return `The password needs at least ${SHORTEST} characters`;
    return info ? wifiMistake(wanted) : '';
  };
  const send = async (e: SubmitEvent) => {
    e.preventDefault();
    if (busy) return;
    const found = mistake();
    setWrong(found);
    if (found) return;
    setBusy(true);
    try {
      if (info) {
        const wifi = listed(wanted);
        await api.setUp({ password: kept ? '' : password, network: wifi.network, wifi_password: wifi.password });
        left(wifi.network);
        return;
      }
      await api.setUp({ code, password, name: kindOfComputer() });
      enter();
    } catch (error) {
      const message = error instanceof Refused ? error.message : 'Setup failed. Try again.';
      setWrong(message);
      // somebody was faster, or the hour is over: another screen is right now
      if (error instanceof Refused && error.code === 'not_allowed') enter(message);
    }
    setBusy(false);
  };
  const ready = {
    code: /^\w{4}-?\w{4}$/.test(code.trim()),
    password: kept || !tooShort(password),
    wifi: !wifiMistake(wanted),
  };
  return (
    <main className="scroller full">
      <div className="plain signin">
        <header>
          <b>{robot}</b>
          <p>Nothing moves during setup.</p>
        </header>
        <h1>Set up</h1>
        <form onSubmit={(e) => void send(e)} noValidate>
          <section>
            <Step n={1} done={info ? undefined : ready.code}>
              {info ? 'Is this your robot?' : "Code on the robot's display"}
            </Step>
            {info ? (
              <p>
                Its display must show <code>{info.code}</code>. If it shows another code, close this page.
              </p>
            ) : (
              <input
                className="codefield"
                aria-label="Code on the robot's display"
                value={code}
                placeholder="____-____"
                autoComplete="off"
                autoCapitalize="none"
                spellCheck={false}
                autoFocus
                onChange={(e) => setCode(e.target.value)}
              />
            )}
          </section>
          <section>
            <Step n={2} done={ready.password}>
              Password
            </Step>
            {kept ? (
              <p>
                Your password is saved.{' '}
                <button type="button" className="linkb" onClick={() => setKept(false)}>
                  Change
                </button>
              </p>
            ) : (
              <>
                <input name="username" autoComplete="username" defaultValue="robot" hidden />
                <PasswordField
                  label="Password for this robot"
                  name="password"
                  autoComplete="new-password"
                  value={password}
                  set={setPassword}
                  counts
                  open
                  suggest={suggest}
                />
                <p>Write it down. The robot has no reset button.</p>
              </>
            )}
          </section>
          {info && (
            <section>
              <Step n={3} done={ready.wifi}>
                Wi-Fi
              </Step>
              <WifiChoice networks={info.networks} wanted={wanted} want={setWanted} />
            </section>
          )}
          <Mistake>{wrong}</Mistake>
          <button type="submit" className={`b main ${busy ? 'busy' : ''}`}>
            <b>{busy ? 'Setting up...' : 'Set up'}</b>
          </button>
        </form>
      </div>
    </main>
  );
}
/** Marked done as it is filled. */
const Step = ({ n, done, children }: { n: number; done?: boolean; children: ReactNode }) => (
  <h2 className={`step ${done ? 'done' : ''}`}>
    <i>{done ? <Sign name="check" /> : n}</i>
    {children}
    {done && <span className="sr">, done</span>}
  </h2>
);

/** Stays on the screen when the robot's Wi-Fi goes away. */
function Watch({ robot, network, page }: { robot: string; network: string; page: string }) {
  return (
    <main className="scroller full">
      <div className="plain" role="status">
        <header>
          <b>{robot}</b>
        </header>
        <h1>Now watch the robot&apos;s display</h1>
        <p>The robot is switching from the setup Wi-Fi to &quot;{network}&quot;. This takes up to 1 min.</p>
        <section>
          <h2>If it shows {robot}.local</h2>
          <ol className="steps">
            <li>This computer returns to &quot;{network}&quot;, usually by itself. Check that it has.</li>
            <li>
              Open <a href={page}>{page.replace('https://', '')}</a> and follow the page.
            </li>
            <li>Sign in with your new password.</li>
          </ol>
        </section>
        <section>
          <h2>If it shows Wi-Fi failed</h2>
          <p>
            Rejoin the Wi-Fi &quot;{robot}&quot; with the same password and open {location.host} to see what went wrong.
            Your robot password is saved.
          </p>
        </section>
      </div>
    </main>
  );
}

export function SetupClosed({ robot, enter }: { robot: string; enter: () => void }) {
  useEffect(() => {
    const timer = setInterval(enter, 5000); // the robot was switched off and on
    return () => clearInterval(timer);
  }, [enter]);
  return (
    <main className="scroller full">
      <div className="plain">
        <header>
          <b>{robot}</b>
        </header>
        <h1>Setup is closed</h1>
        <p>
          No password was set within 1 h of the robot&apos;s start. Turn the robot off and on. Its display then shows a
          new code.
        </p>
      </div>
    </main>
  );
}
