// Taking a photo, and recording a video: one button that starts and ends it.
import { useState } from 'react';
import { api } from '../robot/api.ts';
import { blind } from '../robot/words.ts';
import { useApp } from './app.ts';
import { said } from './asked.ts';
import { Button, Seg } from './buttons.tsx';
import { kept } from './look.ts';
import { Sign } from './signs.tsx';

/** What a recording of everything shows of a home, said wherever one can be begun or ended. */
export const EVERYTHING =
  'Camera pictures with depth, lidar, motion sensor, all servos, orders and events. It shows your home and who is in it. ' +
  'It stays on the robot until you delete it.';

/** Starts a recording of everything, or ends the one that is being made. */
export function RecordEverything({ done }: { done?: () => void }) {
  const { recorder, live, view } = useApp();
  const [busy, setBusy] = useState(false);
  const going = recorder.all?.recording !== undefined;
  const why = blind(view) ? 'No connection' : '';
  const act = () => {
    setBusy(true);
    void (going ? api.endRecording() : api.recordEverything())
      .then(
        (state) => {
          recorder.tellAll(state);
          live.note(going ? 'Recording saved' : 'Recording everything');
          done?.();
        },
        (e: unknown) => live.note(said(e)),
      )
      .finally(() => setBusy(false));
  };
  return (
    <Button look={going ? 'main' : ''} why={why} busy={busy} act={act}>
      {going ? 'Stop recording' : 'Record everything'}
    </Button>
  );
}

export function EndVideo({ done, everything = false }: { done?: () => void; everything?: boolean }) {
  const { busy, end, why } = useEnd(done);
  if (everything) return <RecordEverything done={done} />;
  return (
    <Button look="main" why={why} busy={busy} act={end}>
      Stop recording
    </Button>
  );
}
function useEnd(done?: () => void) {
  const { recorder, live, view } = useApp();
  const [busy, setBusy] = useState(false);
  const end = () => {
    setBusy(true);
    void api
      .endVideo()
      .then(
        (state) => {
          recorder.tell(state);
          live.note('Video saved');
          done?.();
        },
        (e: unknown) => live.note(said(e)),
      )
      .finally(() => setBusy(false));
  };
  return { busy, end, why: blind(view) ? 'No connection' : '' };
}

/** In seconds; the first is how it is delivered. The longest is what the robot allows (messages/http.py). */
const LENGTHS = ['', '60', '300', '1800'] as const;
const longest = () => kept('videoLength', LENGTHS);
/** How long a video becomes that nobody stops. This computer keeps it. */
export function VideoLength() {
  const [now, setNow] = useState(longest);
  return (
    <>
    <Seg label="Video length" now={now}
      choose={(next) => { localStorage.setItem('videoLength', next); setNow(next); }}
      list={LENGTHS.map((value) => ({ value, text: value ? `${Number(value) / 60} min` : 'Until stopped' }))} />
    <RecordEverything />
    </>
  ); // prettier-ignore
}

function useRecord(say: (trouble: string) => void) {
  const { recorder, live } = useApp();
  const [busy, setBusy] = useState(false);
  const begin = () => {
    setBusy(true);
    void api
      .recordVideo(longest() ? Number(longest()) : undefined)
      .then(
        (state) => {
          recorder.tell(state);
          live.note('Recording started');
        },
        (e: unknown) => say(said(e)),
      )
      .finally(() => setBusy(false));
  };
  return { busy, begin, video: recorder.state?.video };
}
/** Taken and kept by the robot, so it is there whatever becomes of this page: in Media. */
function useShot(say: (trouble: string) => void) {
  const { live } = useApp();
  const [busy, setBusy] = useState(false);
  const take = () => {
    setBusy(true);
    void api
      .takePicture()
      .then(
        () => live.note('Photo saved'),
        (e: unknown) => say(said(e)),
      )
      .finally(() => setBusy(false));
  };
  return { busy, take };
}
/** Photo and video, with the connection or dimmed without it. A short note says what went wrong. */
export function useRecorders() {
  const { live, view } = useApp();
  const note = (text: string) => live.note(text);
  const shot = useShot(note);
  const record = useRecord(note);
  const ending = useEnd();
  const why = blind(view) ? 'No connection' : '';
  return [
    { name: 'Take photo', sign: 'camera' as const, look: '', why, busy: shot.busy, act: shot.take },
    record.video
      ? { name: 'Stop recording', sign: 'square' as const, look: 'on', why, busy: ending.busy, act: ending.end }
      : { name: 'Record video', sign: 'dot' as const, look: 'rec', why, busy: record.busy, act: record.begin },
  ];
}
/** In the row of Home. They keep their place, also without a connection. */
export const Recorders = () =>
  useRecorders().map(({ name, sign, look, ...rest }, i) => (
    <Button key={i} look={`tool ${look}`} name={name} {...rest}>
      {!rest.busy && <Sign name={sign} />}
    </Button>
  ));
