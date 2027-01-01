// What waits until the robot lies with its motors off, and starting its programs again.
import { useEffect, useState } from 'react';
import { api } from '../../robot/api.ts';
import { isDown, lost } from '../../robot/words.ts';
import { type App, useApp } from '../../ui/app.ts';
import { said } from '../../ui/asked.ts';
import { Button } from '../../ui/buttons.tsx';

/** Why the robot would refuse a restart, an update or another Wi-Fi now; empty when it would not. */
export const whyNotNow = ({ state }: App) =>
  state !== undefined && state.cannot.lock === undefined && (isDown(state) || state.supply === 'off')
    ? ''
    : 'Lie down and turn off the motors first';

export function RestartButton() {
  const app = useApp();
  const { live, view } = app;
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
    <Button busy={busy} why={whyNotNow(app)} act={() => {
        setBusy(true);
        api.restart().then(
          (r) => {
            if (r.ok) return;
            setBusy(false);
            live.note(r.message ?? "Couldn't restart the programs. Try again.");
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
