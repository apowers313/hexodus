// Pages without the frame's navigation: signing in, and what Stop is before the first use.
import { type SubmitEvent, useState } from 'react';
import { api, Refused } from '../robot/api.ts';
import { useApp } from '../ui/app.ts';
import { Where } from '../ui/body.tsx';
import { Button } from '../ui/buttons.tsx';

/** What the others see until the owner gives this computer a name. */
export const kindOfComputer = () =>
  navigator.userAgent.includes('Mac')
    ? 'Mac'
    : navigator.userAgent.includes('Win')
      ? 'Windows computer'
      : 'Linux computer';

/** `note`: why somebody who was at the first setup is here now. */
export function SignIn({ robot, enter, note = '' }: { robot: string; enter: () => void; note?: string }) {
  const [password, setPassword] = useState('');
  const [show, setShow] = useState(false);
  const [wrong, setWrong] = useState(note);
  const [busy, setBusy] = useState(false);
  const [forgot, setForgot] = useState(false);
  const send = async (e: SubmitEvent) => {
    e.preventDefault();
    if (busy) return;
    if (!password) {
      setWrong('Enter the password.');
      return;
    }
    setBusy(true);
    try {
      await api.login({ password, name: kindOfComputer() });
      enter();
    } catch (error) {
      const { code, message } =
        error instanceof Refused ? error : { code: '', message: "That didn't work. Try again." };
      setWrong(code === 'not_signed_in' ? 'Wrong password.' : message);
    }
    setBusy(false);
  };
  return (
    <main className="scroller full">
      <div className="plain">
        <header>
          <b>{robot}</b>
        </header>
        <h1>Sign in</h1>
        <form onSubmit={(e) => void send(e)}>
          <input name="username" autoComplete="username" defaultValue="robot" hidden />
          <label>
            Password
            <span className="pw">
              <input
                name="password"
                type={show ? 'text' : 'password'}
                autoComplete="current-password"
                value={password}
                autoFocus
                onChange={(e) => setPassword(e.target.value)}
              />
              <button type="button" className="b" onClick={() => setShow(!show)}>
                <b>{show ? 'Hide' : 'Show'}</b>
              </button>
            </span>
          </label>
          {wrong && (
            <p className="err" role="alert">
              {wrong}
            </p>
          )}
          <button type="submit" className={`b main ${busy ? 'busy' : ''}`}>
            <b>Sign in</b>
          </button>
        </form>
        <div>
          <button type="button" className="linkb" aria-expanded={forgot} onClick={() => setForgot(!forgot)}>
            Forgot password?
          </button>
          {forgot && <Forgot />}
        </div>
      </div>
    </main>
  );
}

const Forgot = () => (
  <div className="p-text">
    <p>
      The robot has no reset button, so that nobody who walks past can take it over. A new password is set on its memory
      card:
    </p>
    <ol className="steps">
      <li>Switch the robot off. Take out the card and put it into a computer.</li>
      <li>
        Open the drive ROBOT-SETUP, then the file setup.toml (Windows: &quot;Open with&quot;, Notepad. Mac: TextEdit).
      </li>
      <li>
        Type a new password between the quotes of <code>sign_in_password = &apos;&apos;</code> and save.
      </li>
      <li>Put the card back and switch the robot on.</li>
    </ol>
  </div>
);

export function AboutStop() {
  const { info } = useApp();
  return (
    <div className="intro">
      <div className="p-text">
        <p>
          <b>STOP halts the robot. It stays standing.</b>
        </p>
        <p>
          STOP needs a connection. It is not an emergency stop. If the page can't reach the robot, turn off the power
          switch{info.texts.supply_switch ? ` (${info.texts.supply_switch})` : ''}. The robot drops.
        </p>
        <p>Keep hands away from the legs unless the page says "Motors off".</p>
        {info.texts.stop_button && (
          <p>
            The robot has a small stop button too: {info.texts.stop_button}. Don't reach for it while the robot moves.
          </p>
        )}
        <Where info={info} />
      </div>
    </div>
  );
}
export function FirstUse({ done }: { done: () => void }) {
  const { state, view } = useApp();
  const stopped = state?.status === 'stopped' && !view.stop;
  const [pressed, setPressed] = useState(false);
  const [tried, setTried] = useState(false);
  if (view.stop && !pressed) setPressed(true);
  // the robot is stopped, and by this computer: not by its own button, a program or another page
  const by = state?.last_stop?.by;
  if (pressed && stopped && by?.kind === 'page' && by.name === view.hello?.name && !tried) setTried(true);
  return (
    <div className="plain">
      <h1>Before the first use</h1>
      <AboutStop />
      <p>{tried ? <b>STOP works on this computer.</b> : 'Press STOP now to try it.'}</p>
      {!stopped && (
        <p>
          <Button look="main" act={done}>
            Continue
          </Button>
        </p>
      )}
    </div>
  );
}
