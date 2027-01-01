// Taking a photo, and recording a video: one button that starts and ends it, and how long it lasts.
import { useState } from 'react';
import { api } from '../robot/api.ts';
import { endedText } from '../robot/media.ts';
import { blind } from '../robot/words.ts';
import { useApp } from './app.ts';
import { said } from './asked.ts';
import { Button } from './buttons.tsx';
import { Mistake } from './form.tsx';
import { Sign } from './signs.tsx';

export function EndVideo({ done, look = 'main' }: { done?: () => void; look?: string }) {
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
  return (
    <Button look={look} why={blind(view) ? 'No connection' : ''} busy={busy} act={end}>
      {look.startsWith('rec') && <Sign name="dot" />} Stop recording
    </Button>
  );
}

/** The longest is what the robot allows (messages/http.py). */
const LENGTHS = [
  ['', 'Until stopped'],
  ['60', '1 min'],
  ['300', '5 min'],
  ['1800', '30 min'],
] as const;
function useRecord(say: (trouble: string) => void, length = '') {
  const { recorder, live } = useApp();
  const [busy, setBusy] = useState(false);
  const begin = () => {
    setBusy(true);
    say('');
    void api
      .recordVideo(length ? Number(length) : undefined)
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
export function RecordVideo() {
  const { recorder } = useApp();
  const [length, setLength] = useState('');
  const [trouble, setTrouble] = useState('');
  const { busy, begin, video } = useRecord(setTrouble, length);
  return (
    <>
      {video ? (
        <EndVideo look="" />
      ) : (
        <Button busy={busy} act={begin}>
          {!busy && <Sign name="dot" />} Record video
        </Button>
      )}
      <label className="length">
        Length
        <select disabled={video !== undefined} value={length} onChange={(e) => setLength(e.target.value)}>
          {LENGTHS.map(([value, text]) => (
            <option key={value} value={value}>
              {text}
            </option>
          ))}
        </select>
      </label>
      {video?.waiting && <p className="soft">No camera signal. The recording resumes when it returns.</p>}
      <Mistake>{trouble || (recorder.state && !video && endedText(recorder.state))}</Mistake>
    </>
  );
}

/** Taken and kept by the robot, so it is there whatever becomes of this page: in Media. */
function useShot(say: (trouble: string) => void) {
  const { live } = useApp();
  const [busy, setBusy] = useState(false);
  const take = () => {
    setBusy(true);
    say('');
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
export function TakePhoto() {
  const [trouble, setTrouble] = useState('');
  const { busy, take } = useShot(setTrouble);
  return (
    <>
      <Button look="main" busy={busy} act={take}>
        {!busy && <Sign name="camera" />} Take photo
      </Button>
      <Mistake>{trouble}</Mistake>
    </>
  );
}
/** Both in the rows of Home, where a short note says what went wrong. They keep their place, also without a connection. */
export function Recorders() {
  const { live, view } = useApp();
  const note = (text: string) => {
    if (text) live.note(text);
  };
  const shot = useShot(note);
  const { busy, begin, video } = useRecord(note);
  const why = blind(view) ? 'No connection' : '';
  return (
    <>
      <Button look="rec" why={why} busy={shot.busy} act={shot.take}>
        <Sign name="camera" /> Take photo
      </Button>
      {video ? (
        <EndVideo look="rec on" />
      ) : (
        <Button look="rec" why={why} busy={busy} act={begin}>
          <Sign name="dot" /> Record video
        </Button>
      )}
    </>
  );
}
