// Asking the robot for something a screen shows, and what is said when a request fails.
import { useCallback, useEffect, useState } from 'react';
import { Refused } from '../robot/api.ts';

export const said = (error: unknown) => (error instanceof Refused ? error.message : 'Something went wrong. Try again.');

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
