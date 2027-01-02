// Everything that lives as long as somebody is signed in: the live connection, what the robot is, what was seen.
import type { ComputerInfo, Mistake, RobotInfo } from '../contract/http.ts';
import { api } from './api.ts';
import { History } from './history.ts';
import { Live, type Socket } from './live.ts';
import { Recorder } from './media.ts';
import { hold, isSilent } from './sensors.ts';
import { readUrdf, type Shape, withModel } from './shape.ts';
import { type Fault, faultsNow, lost, sentence } from './words.ts';

export interface Session {
  info: RobotInfo;
  /** seconds that the robot stands with nobody in control; it counts at once */
  setLieDownAfter: (seconds: number) => Promise<void>;
  shape: Shape | undefined;
  /** the same with every part as it looks; a robot without such a drawing keeps the simple shapes. Asked for once */
  look: () => Promise<Shape | undefined>;
  live: Live;
  history: History;
  recorder: Recorder;
  faults: () => Fault[];
  computer: () => ComputerInfo | undefined;
  /** how well the robot receives its Wi-Fi, dBm: the middle of some readings. None over a cable */
  strength: () => number | undefined;
  mistakes: () => Mistake[];
  end: () => void;
}
interface Told {
  signedOut: () => void;
  lostWhileMoving: () => void;
  faultsBegan: (faults: Fault[]) => void;
}

/** Which build of the page this is: its program has another name in each. */
const build = () => document.querySelector('script[type="module"]')?.getAttribute('src') ?? '';
/** The robot serves another page than this one. It got another release while this one stood open, or slept in the browser. */
async function older(): Promise<boolean> {
  const now = await api.page();
  // once: a page that is still the same after it was loaded anew is used
  return now !== '' && !now.includes(build()) && sessionStorage.getItem('reloadedFrom') !== build();
}
/** The note that the connection is back must outlive the page that would show it. */
function loadAnew(note = true) {
  if (note) sessionStorage.setItem('back', 'yes');
  sessionStorage.setItem('reloadedFrom', build());
  location.reload();
}

export async function begin(told: Told): Promise<Session> {
  const [info, old] = await Promise.all([api.robot(), older()]);
  if (old) {
    loadAnew(false);
    return new Promise(() => undefined);
  }
  const shape = await api.urdf().then(readUrdf, () => undefined);
  let look: Promise<Shape | undefined> | undefined;
  const history = new History();
  const recorder = new Recorder();
  let faults: Fault[] = [];
  let computer: ComputerInfo | undefined;
  let strengths: number[] = [];
  let mistakes: Mistake[] = [];
  let refused = false;

  const live: Live = new Live({
    connect: () => new WebSocket(`${location.origin.replace(/^http/, 'ws')}/api/v1/live`) as unknown as Socket,
    answers: api.answers,
    postStop: api.stop,
    signedOut: told.signedOut,
    onLostWhileMoving: told.lostWhileMoving,
    sentence: (result) => sentence(result, info, live.view.hello?.name),
    onRefusal: (result) => history.readRefusal(result, info),
    // after a restart the robot may be another one: calibrated, with other limits
    onBack: () =>
      void Promise.all([api.robot(), older()]).then(([now, old]) => {
        if ((old || JSON.stringify(now) !== JSON.stringify(info)) && !live.view.stop) loadAnew();
      }, () => undefined), // prettier-ignore
    onEvent: (event) => history.readEvent(event, live.view, info),
    onState: (state) => {
      history.readState(state, live.view, info);
      const wrong = state.warnings.some((w) => w.code === 'settings_refused');
      if (wrong && !refused) void api.settings().then((s) => (mistakes = s.mistakes), () => undefined); // prettier-ignore
      if (!wrong) mistakes = [];
      refused = wrong;
      faults = faultsNow(live.view, info, { mistakes, silent: info.sensors.filter(isSilent).map((s) => s.name) });
      const { began } = history.readFaults(faults);
      if (began.length) told.faultsBegan(began);
      const release = live.view.hello?.release;
      // the robot runs another release than the one this page came from
      if (release && release !== info.release && sessionStorage.getItem('reloadedFor') !== release) {
        sessionStorage.setItem('reloadedFor', release);
        loadAnew();
      }
    },
  });
  void api.stops().then((stops) => history.readStops(stops, live.view.hello?.name), () => undefined); // prettier-ignore

  let asking = false; // over a weak Wi-Fi an answer may take longer than the time to the next question
  const askComputer = () => {
    if (asking || lost(live.view) || document.hidden) return;
    asking = true;
    void api.computer().then((c) => {
      computer = c;
      strengths = c.network?.signal === undefined ? [] : [...strengths.slice(-4), c.network.signal];
      // these have a line already when somebody comes to look
      history.readMeter('load', c.now, c.load);
      history.readMeter('memory', c.now, 1 - c.memory[0] / Math.max(1, c.memory[1]));
      if (c.temperature !== undefined) history.readMeter('temperature', c.now, c.temperature);
    }, () => (computer = undefined)).finally(() => (asking = false)); // prettier-ignore
  };
  askComputer();
  const timer = setInterval(askComputer, 2000);
  const askVideo = () => {
    if (!lost(live.view) && !document.hidden) void recorder.ask();
  };
  const films = info.sensors.some((s) => s.kinds.includes('color')) && !info.replay;
  if (films) askVideo();
  const videoTimer = films ? setInterval(askVideo, 2000) : undefined;
  const seen = () => live.setVisible(!document.hidden);
  const leave = () => live.leave();
  document.addEventListener('visibilitychange', seen);
  addEventListener('pagehide', leave);
  addEventListener('pageshow', seen);
  // a Stop that nobody confirmed goes on after the page was loaded anew
  const unconfirmed = sessionStorage.getItem('stop') === 'sent';
  const watched = live.subscribe(() => {
    hold(lost(live.view));
    if (live.view.stop) sessionStorage.setItem('stop', 'sent');
    else sessionStorage.removeItem('stop');
  });
  live.start();
  if (unconfirmed && !info.replay) live.stop(); // at this address there may have been a robot before
  if (sessionStorage.getItem('back')) live.note('Reconnected');
  sessionStorage.removeItem('back');
  live.setVisible(!document.hidden);
  return {
    info,
    setLieDownAfter: async (seconds) => {
      await api.lieDownAfter(seconds);
      info.lie_down_after = seconds;
    },
    shape,
    look: () =>
      (look ??= api.model().then(
        (drawn) => shape && withModel(shape, drawn),
        () => {
          look = undefined; // the next one who opens the model asks again
          return shape;
        },
      )),
    live,
    history,
    recorder,
    faults: () => faults,
    computer: () => computer,
    strength: () => strengths.toSorted((a, b) => a - b)[strengths.length >> 1],
    mistakes: () => mistakes,
    end: () => {
      clearInterval(timer);
      clearInterval(videoTimer);
      watched();
      document.removeEventListener('visibilitychange', seen);
      removeEventListener('pagehide', leave);
      removeEventListener('pageshow', seen);
      live.end();
    },
  };
}
