// Logs: what is wrong now, and what happened, each as a tab.
import { useState } from 'react';
import { useApp } from '../ui/app.ts';
import { Tabs } from '../ui/tabs.tsx';
import { Faults, Log } from './lists.tsx';

export const FILTERS = ['', 'faults', 'all'];
/** `filter`: from the address. Without one the faults when there are any, as they were when the screen was opened. */
export function Logs({ filter }: { filter: string }) {
  const { faultList, state, go } = useApp();
  const [first, setFirst] = useState<string>();
  if (!first && state) setFirst(faultList.length ? 'faults' : 'all');
  const now = filter || first;
  if (!now) return null;
  return (
    <>
      <Tabs title label="Logs" now={now} choose={(to) => go(`/logs/${to}`)}
        list={[{ value: 'faults', text: 'Faults', mark: faultList.length || undefined }, { value: 'all', text: 'Log' }]} />
      {now === 'faults' ? <Faults /> : <Log />}
    </>
  ); // prettier-ignore
}
