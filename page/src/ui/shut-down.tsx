// Shutting the robot's computer down: one question, lying down first where the robot stands, and what a person does then.
import { useEffect, useState } from 'react';
import type { RobotInfo } from '../contract/http.ts';
import type { State } from '../contract/live.out.ts';
import { api } from '../robot/api.ts';
import type { Live, View } from '../robot/live.ts';
import { blind, isDown, lost, other, powerSwitch, sentence } from '../robot/words.ts';
import { type App, useApp } from './app.ts';
import { said } from './asked.ts';
import { postureWhy } from './posture.tsx';

/** Why a button under Settings does nothing in a replay. */
export const RECORDED = 'This is a recording, not the robot';
class NotDown extends Error {}
const lies = (state: State) => state.status !== 'lying_down' && (isDown(state) || state.supply === 'off');

/** Why the robot cannot be shut down now; empty when it can. */
export function whyOn(app: App): string {
  const { view, state } = app;
  if (app.info.replay) return RECORDED;
  if (blind(view) || !state) return 'No connection';
  const by = other(view);
  if (by) return `${by.name} is in control`;
  if (lies(state)) return state.cannot.lock ? 'The robot is busy. Try again in a moment.' : '';
  // after a stop a person looks first: somebody may have a hand under the robot
  return state.status === 'stopped' || view.stopping ? 'Clear the stop first' : postureWhy(app, 0);
}

const BEGINS = 10_000; // a last step ends and all servos are read before it lies down
/** Until it lies with its motors off. Throws the reason when it does not get there. */
const down = (live: Live, info: RobotInfo) =>
  new Promise<void>((done, failed) => {
    let began = false;
    const look = () => {
      const view: View = live.get();
      const { state } = view;
      const by = other(view);
      const why = lost(view)
        ? 'The connection was lost.'
        : view.stop || view.stopping || state?.status === 'stopped'
          ? 'The robot was stopped while it lay down.'
          : by
            ? sentence({ error: 'held_by_other', holder: state?.holder }, info, view.hello?.name)
            : '';
      began ||= state?.status === 'lying_down';
      if (why) end(why);
      else if (state && lies(state)) end();
      else if (began && state?.status !== 'lying_down') end('The robot did not get to lie down.');
    };
    const late = setTimeout(() => {
      if (!began) end('The robot did not begin to lie down.');
    }, BEGINS);
    const forget = live.subscribe(look);
    function end(why?: string) {
      clearTimeout(late);
      forget();
      if (why) failed(new NotDown(why));
      else done();
    }
    look();
  });

/** The question and all that follows it, for the menu and for Settings. */
export function useShutDown(): [why: string, ask: () => void] {
  const app = useApp();
  const { live, info, state, view, confirm, pop, off } = app;
  const first = state !== undefined && !lies(state);
  const go = async () => {
    if (first) {
      const begun = await live.lieDown();
      if (!begun.ok)
        throw new NotDown(begun.error ? sentence(begun, info, view.hello?.name) : 'The robot did not answer.');
      await down(live, info);
    }
    if (live.get().inControl) await live.release();
    off({ within: (await api.powerOff()).within, by: powerSwitch(info) });
  };
  const ask = () => {
    const text = `${first ? 'The robot lies down first. ' : ''}To turn it on again, somebody has to be at the robot and use its power switch.`;
    const title = first ? 'Lie down and shut down?' : 'Shut down?';
    confirm(null, { title, text, yes: first ? 'Lie down and shut down' : 'Shut down', danger: true }, () => {
      go().catch((error: unknown) => {
        const body = (
          <>
            <h2>The robot was not shut down</h2>
            <p>{error instanceof NotDown ? error.message : said(error)}</p>
          </>
        );
        // later: the press on STOP that ended it is still on its way, and would close this again
        setTimeout(() => pop({ near: null, ask: false, label: 'The robot was not shut down', body }), 0);
      });
    });
  };
  return [whyOn(app), ask];
}

export interface Off {
  /** seconds after which a robot that still answers has not shut down, as it says itself */
  within: number;
  /** its power switch, in words */
  by: string;
}
/** In place of every screen: that the robot answers no more is what was asked for, not a lost connection. */
export function ShutDown({ robot, off, back }: { robot: string; off: Off; back: () => void }) {
  const [end] = useState(() => performance.now() + off.within * 1000);
  const [left, setLeft] = useState(off.within);
  const [still, setStill] = useState<boolean>(); // whether it still answers after that
  const over = left <= 0;
  useEffect(() => {
    if (over) return;
    const timer = setInterval(() => setLeft(Math.ceil((end - performance.now()) / 1000)), 1000);
    return () => clearInterval(timer);
  }, [over, end]);
  useEffect(() => {
    if (!over || still) return;
    let gone = false;
    const look = () =>
      void api.answers().then((answers) => {
        if (gone) return;
        if (answers && still === false)
          back(); // somebody turned it on again
        else setStill(answers);
      });
    if (still === undefined) look();
    const again = setInterval(look, 5000);
    return () => {
      gone = true;
      clearInterval(again);
    };
  }, [over, still, back]);
  const title = still
    ? 'The robot did not shut down'
    : still === false
      ? "Look at the robot's display"
      : 'Shutting down';
  return (
    <main className="scroller full">
      <div className="plain">
        <header>
          <b>{robot}</b>
        </header>
        <div role="status">
          <h1>{title}</h1>
        </div>
        {still ? (
          <>
            <p>It still answers after {off.within} seconds. Go back and try again, or turn off the {off.by}.</p>
            <Back act={back} />
          </>
        ) : still === false ? (
          <>
            {/* silence does not show that it is off: a program that hangs may keep the computer working */}
            <p>The robot answers no more. When its display says "Safe to switch off", turn off the {off.by}.</p>
            <p>If it does not say so after some minutes, the computer may still be working. Turn the switch off all the same.</p>
            <p>To start the robot again, turn that switch on. This page cannot do it.</p>
          </>
        ) : (
          <>
            <p>
              Do not turn off the power switch yet. Wait <b>{Math.max(0, left)} s</b>.
            </p>
            <p>The robot stops answering before it is off. That is not a fault.</p>
          </>
        )}
      </div>
    </main>
  ); // prettier-ignore
}
const Back = ({ act }: { act: () => void }) => (
  <button type="button" className="b main" onClick={act}>
    <b>Back to the robot</b>
  </button>
);
