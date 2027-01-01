// The first setup, while the robot has no password: over a network with the code of the display, or over the robot's own
// Wi-Fi, where being connected is the proof.
import { type SubmitEvent, useEffect, useState } from 'react';
import type { SetupInfo } from '../contract/http.ts';
import { api, Refused } from '../robot/api.ts';
import { suggest } from '../robot/suggest.ts';
import { kindOfComputer } from './sign-in.tsx';
import { listed, type Wanted, wifiMistake, WifiChoice } from './wifi.tsx';
import './set-up.css';

const SHORTEST = 15;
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
  const [show, setShow] = useState(true);
  const [kept, setKept] = useState(info?.password_kept === true);
  const [wanted, setWanted] = useState<Wanted>({ network: '', other: '', password: '' });
  const [wrong, setWrong] = useState(
    info?.failed ? `The robot could not join "${info.network ?? ''}": ${WHY[info.failed]}` : '',
  );
  const [busy, setBusy] = useState(false);
  const length = Array.from(password).length;
  const mistake = () => {
    if (!info && !code.trim()) return "Type the code from the robot's display.";
    if (!kept && length < SHORTEST) return `Use at least ${SHORTEST} characters. This one has ${length}.`;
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
      const message = error instanceof Refused ? error.message : "That didn't work. Try again.";
      setWrong(message);
      // somebody was faster, or the hour is over: another screen is right now
      if (error instanceof Refused && error.code === 'not_allowed') enter(message);
    }
    setBusy(false);
  };
  return (
    <main className="scroller full">
      <div className="plain">
        <header>
          <b>{robot}</b>
          <p>Nothing moves during setup.</p>
        </header>
        <h1>Set up {robot}</h1>
        <form onSubmit={(e) => void send(e)} noValidate>
          <section>
            <h2>1. {info ? 'Is this your robot?' : "The code on the robot's display"}</h2>
            {info ? (
              <p>
                You are connected straight to the robot. Its display shows <code>{info.code}</code>. If it shows another
                code, close this page: it is not your robot.
              </p>
            ) : (
              <>
                <input
                  className="codefield"
                  aria-label="Code"
                  aria-describedby="code-rule"
                  value={code}
                  placeholder="____-____"
                  autoComplete="off"
                  autoCapitalize="none"
                  spellCheck={false}
                  autoFocus
                  onChange={(e) => setCode(e.target.value)}
                />
                <p id="code-rule" className="how">
                  It follows the word &quot;code&quot;. It shows that you are standing next to the robot.
                </p>
              </>
            )}
          </section>
          <section>
            <h2>2. A password for this robot</h2>
            {kept ? (
              <p>
                The password you chose is kept.{' '}
                <button type="button" className="linkb" onClick={() => setKept(false)}>
                  Choose another one
                </button>
              </p>
            ) : (
              <>
                <input name="username" autoComplete="username" defaultValue="robot" hidden />
                <span className="pw">
                  <input
                    name="password"
                    aria-label="Password for this robot"
                    aria-describedby="password-rule"
                    type={show ? 'text' : 'password'}
                    autoComplete="new-password"
                    autoCapitalize="none"
                    spellCheck={false}
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                  />
                  <button type="button" className="b" onClick={() => {
                      setPassword(suggest());
                      setShow(true);
                    }}>
                    <b>Suggest one</b>
                  </button>
                  <button type="button" className="b" onClick={() => setShow(!show)}>
                    <b>{show ? 'Hide' : 'Show'}</b>
                  </button>
                </span>
                <p id="password-rule" className="how">
                  {length < SHORTEST ? `${length} of ${SHORTEST} characters. ` : 'Long enough. '}
                  Whoever knows it can drive the robot and see through its camera, so it is long: at least {SHORTEST}{' '}
                  characters. Four words do it, like maple-river-candle-fox. Write it down. The robot has no reset button.
                </p>
              </>
            )}
          </section>
          {info && (
            <section>
              <h2>3. Your Wi-Fi</h2>
              <WifiChoice networks={info.networks} wanted={wanted} want={setWanted} />
            </section>
          )}
          {wrong && (
            <p className="err" role="alert">
              {wrong}
            </p>
          )}
          <button type="submit" className={`b main ${busy ? 'busy' : ''}`}>
            <b>Set up</b>
          </button>
        </form>
      </div>
    </main>
  ); // prettier-ignore
}

/** Stays on the screen when the robot's Wi-Fi goes away. */
function Watch({ robot, network, page }: { robot: string; network: string; page: string }) {
  return (
    <main className="scroller full">
      <div className="plain" role="status">
        <header>
          <b>{robot}</b>
        </header>
        <h1>Now watch the robot&apos;s display</h1>
        <p>The robot is leaving this setup Wi-Fi to join &quot;{network}&quot;. This takes up to a minute.</p>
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
            Join the Wi-Fi &quot;{robot}&quot; again, with the same password, and open {location.host}. The page says
            what went wrong. Your robot password is kept.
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
          Nobody chose a password within an hour of the robot&apos;s start. Switch the robot off and on: its display
          then shows a new code.
        </p>
      </div>
    </main>
  );
}
