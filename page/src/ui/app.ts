// What every screen can reach: the robot as it is now, and the few things the page itself remembers.
import { createContext, type ReactNode, useContext, useEffect, useReducer, useRef } from 'react';
import type { State } from '../contract/live.out.ts';
import type { View } from '../robot/live.ts';
import { feed, type Reading } from '../robot/sensors.ts';
import type { SensorIn } from '../contract/sensors.in.ts';
import type { Session } from '../robot/session.ts';
import type { Controls } from './controls.ts';
import type { Off } from './shut-down.tsx';
import { bodyUnknown, refusal, busyMoving, type Fault, isDown } from '../robot/words.ts';

/** Choices of the moment. They are not kept. */
export interface Choices {
  /** the one that is open under Logs, Faults */
  fault?: string;
}
export interface Pop {
  near: HTMLElement | null;
  body: ReactNode;
  /** it asks something, so it goes when the robot's state changes */
  ask: boolean;
  label: string;
  /** the list of the screens: it lies at the left, from the line down */
  menu?: boolean;
}
export interface App extends Session {
  controls: Controls;
  view: View;
  state: State | undefined;
  faultList: Fault[];
  path: string;
  go: (path: string) => void;
  choices: Choices;
  choose: (change: Partial<Choices>) => void;
  pop: (pop: Pop | null) => void;
  confirm: (
    near: HTMLElement | null,
    ask: { title: string; text: string; yes: string; danger?: boolean },
    act: () => void,
  ) => void;
  signOut: () => void;
  /** The robot's computer shuts down: the page leaves it. */
  off: (off: Off) => void;
}
export const AppContext = createContext<App | null>(null);
export function useApp(): App {
  const app = useContext(AppContext);
  if (!app) throw new Error('outside of the page');
  return app;
}

/** The newest item of a sensor while this part of the page is shown. It draws again at every item and twice a second. */
export function useFeed(name: string | undefined, want: SensorIn['want'], every: number): Reading {
  const [, again] = useReducer((n: number) => n + 1, 0);
  const wanted = JSON.stringify(want);
  const watcher = useRef({ every, tell: again });
  // Another pace goes on with the same connection. Watching anew would begin without a picture, and a key pressed in that
  // moment, just after taking control, would count as pressed without one: a single step.
  useEffect(() => {
    watcher.current.every = every;
  }, [every]);
  useEffect(() => {
    if (name === undefined) return;
    const stop = feed(name, JSON.parse(wanted) as SensorIn['want']).watch(watcher.current);
    const timer = setInterval(again, 500);
    return () => {
      stop();
      clearInterval(timer);
    };
  }, [name, wanted]);
  return name === undefined ? { rate: 0 } : feed(name, want).reading();
}
/** Milliseconds between two pictures: a page that is not in control asks for two a second. */
export const pictureEvery = (view: View) => (view.inControl ? 60 : 500);

export type Action = 'walk' | 'pose' | 'joints';
/** This page may move the robot now, and the robot would not refuse it. */
export function ready({ view, state }: Pick<App, 'view' | 'state'>, action: Action = 'walk'): boolean {
  return (
    !bodyUnknown(view) &&
    view.inControl &&
    !view.stopping &&
    view.stop === '' &&
    state !== undefined &&
    state.posture === 'standing' &&
    !isDown(state) &&
    state.status !== 'stopped' &&
    !busyMoving(state) &&
    refusal(state, action) === undefined
  );
}
/** Why the motion controls are dimmed although the robot is ready; empty when they work. */
export const slow = (view: View) => (view.weak && view.delay > 500 ? 'Connection too slow to drive' : '');
