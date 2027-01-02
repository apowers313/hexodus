// The button that stands the robot up and lays it down.
import { blind, busyMoving, isDown, other, refusal, sentence } from '../robot/words.ts';
import { type App, useApp } from './app.ts';
import { Button } from './buttons.tsx';
import { ToolSign } from './signs.tsx';

type End = 0 | 1;
/** 0 lying, 1 standing, between them when neither is true or nobody knows. */
function placeOf({ view, state }: App): End | 0.5 {
  if (blind(view) || !state) return 0.5;
  if (state.playing === 'stand') return 1;
  if (state.status === 'lying_down' || isDown(state)) return 0;
  return state.posture === 'standing' ? 1 : 0.5;
}
/** Why it cannot lie down (0) or stand up (1) now; empty when it can. */
export function postureWhy(app: App, end: End): string {
  const { view, state, info } = app;
  if (blind(view) || !state) return 'No connection';
  const by = other(view);
  if (by && state.status !== 'stopped') return `${by.name} is in control`;
  const no = refusal(state, end ? 'stand' : 'lie_down');
  if (!no) return '';
  return no === 'stopped' ? 'Clear the stop first' : sentence({ error: no }, info);
}

/** One press stands the robot up or lays it down. The sign is the posture that it has. */
export function Posture({ look = '' }: { look?: string }) {
  const app = useApp();
  const { live, state, controls } = app;
  const place = placeOf(app);
  const ends = ([1, 0] as const).filter((end) => end !== place);
  const to = ends.find((end) => !postureWhy(app, end)) ?? ends[0] ?? 1;
  const busy = busyMoving(state);
  return (
    <Button
      look={`${look} posture ${place === 1 ? 'up' : ''}`}
      name={to ? 'Stand up' : 'Lie down'}
      why={postureWhy(app, to)}
      busy={busy}
      act={() => {
        // it slides to where the sign of picking up was just pressed: the second tap there is not meant for it
        if (!controls.viewTurned()) void (to ? live.stand() : live.lieDown());
      }}
    >
      <ToolSign name={place === 1 ? 'standing' : 'lying'} />
    </Button>
  );
}
