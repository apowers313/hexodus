// Security: the password, the keys with which programs sign in, and signing out.
import { type SubmitEvent, useId, useState } from 'react';
import type { ApplicationKey } from '../../contract/http.ts';
import { api, Refused } from '../../robot/api.ts';
import { lost } from '../../robot/words.ts';
import { useApp } from '../../ui/app.ts';
import { said, useAsked } from '../../ui/asked.ts';
import { Button } from '../../ui/buttons.tsx';
import { Box, Mistake, Rows, TypedRow } from '../../ui/form.tsx';
import { Over } from '../../ui/over.tsx';
import { PasswordField, tooShort } from '../../ui/password.tsx';
import { Facts, FarEnd } from '../../ui/table.tsx';
import { timeText } from '../home.tsx';
import { askSession } from './device.tsx';

export function Security() {
  const { state, view, confirm, signOut } = useApp();
  return (
    <>
      <Password />
      <Keys />
      <div>
        <Button act={(el) =>
            view.inControl && state?.posture === 'standing' && !lost(view)
              ? confirm(el, { title: 'Sign out?', text: 'The robot lies down when no one is in control.', yes: 'Sign out' }, signOut)
              : signOut()
          }>
          Sign out
        </Button>
      </div>
    </>
  ); // prettier-ignore
}

function Password() {
  const { live } = useApp();
  const [old, setOld] = useState('');
  const [next, setNext] = useState('');
  const [wrong, setWrong] = useState({ old: '', next: '', all: '' });
  const [busy, setBusy] = useState(false);
  const send = async (e: SubmitEvent) => {
    e.preventDefault();
    const found = { old: old ? '' : 'Enter the current password', next: tooShort(next), all: '' };
    setWrong(found);
    if (found.old || found.next) return;
    setBusy(true);
    try {
      await api.password({ current: old, new: next });
      setOld('');
      setNext('');
      live.note('Password changed');
    } catch (error) {
      const guess = error instanceof Refused && error.code === 'not_signed_in';
      setWrong({ old: guess ? 'Wrong password' : '', next: '', all: guess ? '' : said(error) });
    }
    setBusy(false);
  };
  return (
    <Box title="Password">
      <form onSubmit={(e) => void send(e)} noValidate>
        <input name="username" autoComplete="username" defaultValue="robot" hidden />
        <PasswordField
          label="Current password"
          autoComplete="current-password"
          value={old}
          set={setOld}
          wrong={wrong.old}
        />
        <PasswordField
          label="New password"
          autoComplete="new-password"
          value={next}
          set={setNext}
          counts
          wrong={wrong.next}
        />
        <small>Signs out all your other devices.</small>
        <Mistake>{wrong.all}</Mistake>
        <Button submit look="main" busy={busy}>
          Change password
        </Button>
      </form>
    </Box>
  );
}

// ---------------------------------------------------------------- application keys

const askKeys = () => api.keys();
const when = (time: string | undefined) => time && timeText(Date.parse(time));
export const keysText = (n: number) => `${n} application key${n === 1 ? '' : 's'}`;

function Keys() {
  const { live } = useApp();
  const [keys, again, wrong] = useAsked(askKeys, 10_000);
  const [session] = useAsked(askSession);
  const [made, setMade] = useState<{ name: string; secret: string }>();
  const show = (name: string) => (secret: string) => {
    setMade({ name, secret });
    again();
  };
  return (
    <Box title="Application keys">
      <p>Your programs sign in with a key. Give each program or computer its own.</p>
      {wrong && <p className="err">{wrong}</p>}
      {keys?.map((key) => <OneKey key={key.id} of={key} made={show(key.name)} again={again} />)}
      <Rows>
        <TypedRow
          name="New key"
          value=""
          maxLength={40}
          placeholder="Name"
          check={(name) => (name ? '' : 'Enter a name')}
          save={(name) => api.newKey(name).then(show(name))}
          button="Create key"
          done="Key created"
        />
      </Rows>
      <h3>Assistant</h3>
      <Facts list={[['State', session && (session.assistant ? 'Set' : 'Not set')]]} />
      <p className="soft">This key is set in the setup file on the robot's SD card.</p>
      {made && <NewKey {...made} close={() => setMade(undefined)} note={(text) => live.note(text)} />}
    </Box>
  ); // prettier-ignore
}

function OneKey({ of: key, made, again }: { of: ApplicationKey; made: (key: string) => void; again: () => void }) {
  const { live, confirm } = useApp();
  const failed = (e: unknown) => {
    live.note(said(e));
    again();
  };
  return (
    <section className="key" aria-label={key.name}>
      <h3>{key.name}</h3>
      <Facts
        list={[
          ['Created', when(key.created)],
          ['Last used', when(key.used)],
        ]}
      />
      <div className="acts">
        <Button act={(el) =>
            confirm(el, { title: 'Create a new key?', text: 'Programs using the old key will stop working.', yes: 'Create new key' }, () =>
              void api.replaceKey(key.id).then(made, failed),
            )
          }>
          Create new key...
        </Button>
        <FarEnd>
          <Button look="danger" act={(el) =>
              confirm(el, { title: 'Delete key?', text: 'Programs using this key will stop working.', yes: 'Delete key', danger: true }, () =>
                void api.deleteKey(key.id).then(() => {
                  live.note('Key deleted');
                  again();
                }, failed),
              )
            }>
            Delete...
          </Button>
        </FarEnd>
      </div>
    </section>
  ); // prettier-ignore
}

/** Shown once: the robot keeps only what it needs to check it. */
function NewKey({ name, secret, close, note }: { name: string; secret: string; close: () => void; note: (text: string) => void }) {
  const id = useId();
  const copy = () => {
    // without https a browser has no clipboard; the key can be marked and copied by hand
    const { clipboard } = navigator as { clipboard?: Clipboard };
    const byHand = () => {
      document.querySelector<HTMLInputElement>(`[id="${id}"]`)?.select();
      note('Copy the selected key');
    };
    if (clipboard) void clipboard.writeText(secret).then(() => note('Copied'), byHand);
    else byHand();
  };
  return (
    <Over label={`Application key: ${name}`}>
      <h2>Application key: {name}</h2>
      <p>
        <span className="field">
          <input id={id} className="newkey" readOnly value={secret} aria-label="Key" onFocus={(e) => e.target.select()} />
          <button type="button" onClick={copy}>
            Copy
          </button>
        </span>
      </p>
      <p>
        <b>Shown once.</b> Copy it now.
      </p>
      <div className="acts">
        <FarEnd>
          <Button look="main" act={close}>
            Done
          </Button>
        </FarEnd>
      </div>
    </Over>
  );
} // prettier-ignore
