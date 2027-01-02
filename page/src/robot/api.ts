// Requests to the robot under /api/v1.
import type * as Http from '../contract/http.ts';
import type { Drawn } from './shape.ts';

export class Refused extends Error {
  readonly code: string;
  readonly detail: Partial<Http.ErrorDetail>;
  constructor(code: string, detail: Partial<Http.ErrorDetail>) {
    super(detail.message ?? 'Robot not responding. Try again.');
    this.code = code;
    this.detail = detail;
  }
}

async function ask(path: string, init: RequestInit, seconds: number): Promise<Response> {
  let answer: Response;
  try {
    answer = await fetch(`/api/v1/${path}`, { signal: AbortSignal.timeout(seconds * 1000), ...init });
  } catch {
    throw new Refused('no_answer', {});
  }
  if (answer.ok) return answer;
  const body = (await answer.json().catch(() => undefined)) as Partial<Http.ErrorBody> | undefined;
  throw new Refused(body?.error?.code ?? 'internal', body?.error ?? {});
}
const read = async <T>(path: string, seconds = 10) => (await (await ask(path, {}, seconds)).json()) as T;
const post = (path: string, body?: object, seconds = 10) =>
  ask(
    path,
    { method: 'POST', ...(body && { headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) }) },
    seconds,
  );
const made = async (answer: Response) => ((await answer.json()) as Http.ApplicationKeyMade).key;
const update = async (what: string, body?: object) =>
  (await (await post(`update/${what}`, body, 60)).json()) as Http.UpdateResult;

export const api = {
  /** The page as the robot serves it now; empty when it does not. */
  page: () =>
    fetch('/', { cache: 'no-cache', signal: AbortSignal.timeout(10_000) })
      .then((answer) => (answer.ok ? answer.text() : ''))
      .catch(() => ''),
  /** The robot answers at all, whatever it says. */
  answers: () =>
    fetch('/api/v1/session', { signal: AbortSignal.timeout(4000) }).then(
      () => true,
      () => false,
    ),
  session: () => read<Http.SessionInfo>('session'),
  robot: () => read<Http.RobotInfo>('robot'),
  urdf: async () => (await ask('robot/urdf', {}, 10)).text(),
  model: () => read<Drawn>('robot/model', 30),
  computer: () => read<Http.ComputerInfo>('computer'),
  meters: () => read<Http.Meters>('meters'),
  stops: () => read<Http.Stops>('stops'),
  settings: () => read<Http.SettingsReport>('settings'),
  /** Some lines that the robot's programs wrote, newest first. */
  logLines: (part?: Http.LogLine['part'], before?: string) =>
    read<Http.LogLines>(`logs/lines?${new URLSearchParams({ ...(part && { part }), ...(before && { before }) })}`, 60),
  check: () => read<Http.CheckReport>('check', 60),
  update: () => read<Http.UpdateStatus>('update'),
  setup: () => read<Http.SetupInfo>('setup'),
  setUp: (body: Http.SetUp) => post('setup', body, 30),
  wifi: () => read<Http.WifiList>('wifi', 60),
  joinWifi: (body: Http.JoinWifi) => post('wifi', body, 180),
  forgetWifi: (body: Http.ForgetWifi) => post('wifi/forget', body, 60),
  selfCheck: () => read<Http.SelfCheck>('self-check'),
  startSelfCheck: () => post('self-check'),
  endSelfCheck: () => post('self-check/end'),
  undoSelfCheck: () => post('self-check/undo'),
  login: (body: Http.Login) => post('login', body, 60), // checked one after the other, those of others too
  logout: () => post('logout'),
  password: (body: Http.NewPassword) => post('password', body),
  computerName: (name: string) => post('computer-name', { name }),
  display: (body: Http.DisplayText) => post('display', body),
  keys: async () => (await read<Http.ApplicationKeys>('application-keys')).keys,
  /** The key itself is told this once. */
  newKey: async (name: string) => made(await post('application-keys', { name })),
  replaceKey: async (id: string) => made(await post(`application-keys/${id}`)),
  deleteKey: (id: string) => ask(`application-keys/${id}`, { method: 'DELETE' }, 10),
  media: () => read<Http.MediaList>('media', 30),
  takePicture: async () => (await (await post('media/picture', undefined, 30)).json()) as Http.MediaFile,
  deleteMedia: (name: string) => ask(`media/${name}`, { method: 'DELETE' }, 30),
  video: () => read<Http.VideoState>('video'),
  recordVideo: async (seconds?: number) =>
    (await (await post('video', seconds === undefined ? undefined : { seconds }, 30)).json()) as Http.VideoState,
  endVideo: async () => (await (await post('video/end', undefined, 30)).json()) as Http.VideoState,
  recording: () => read<Http.RecordingState>('recording'),
  recordEverything: async () => (await (await post('recording', undefined, 30)).json()) as Http.RecordingState,
  endRecording: async () => (await (await post('recording/end', undefined, 30)).json()) as Http.RecordingState,
  replay: () => read<Http.ReplayState>('replay'),
  setReplay: async (body: Http.SetReplay) => (await (await post('replay', body)).json()) as Http.ReplayState,
  batteryWarning: (percent: number) => post('settings/battery-warning', { percent }),
  lieDownAfter: (seconds: number) => post('settings/lie-down-after', { seconds }),
  chimes: () => read<Http.Chimes>('chimes'),
  setChime: (body: Http.SetChime) => post('chimes', body),
  checkChime: async (body: Http.ChimeText) => (await (await post('chimes/check', body)).json()) as Http.Chime,
  playChime: (body: Http.ChimeText) => post('chimes/play', body),
  calibrate: (body: Http.Calibration) => post('calibration', body),
  updateCheck: () => update('check'),
  install: (version: string) => update('install', { version }),
  goBack: () => update('go-back'),
  restart: () => update('restart'),
  powerOff: async () => (await (await post('update/power-off', undefined, 65)).json()) as Http.ShutDown,
  /** Goes on after the page is gone. */
  stop: async (): Promise<{ guardSilent: boolean }> => {
    try {
      await ask('stop', { method: 'POST', keepalive: true, headers: { 'Content-Type': 'application/json' }, body: '{"reason":"page_stop"}' }, 2);
    } catch (e) {
      return { guardSilent: e instanceof Refused && e.code === 'guard_silent' };
    }
    return { guardSilent: false };
  }, // prettier-ignore
};
