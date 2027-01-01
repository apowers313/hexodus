// Recording a video: one button that starts and ends it, and how long it lasts.
import { useState } from 'react';
import { api } from '../robot/api.ts';
import { endedText } from '../robot/media.ts';
import { useApp } from './app.ts';
import { said } from './asked.ts';
import { Button } from './buttons.tsx';
import { Mistake } from './form.tsx';
import { Sign } from './signs.tsx';

export function EndVideo({ done, look = 'main' }: { done?: () => void; look?: string }) {
  const { recorder, live } = useApp();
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
    <Button look={look} busy={busy} act={end}>
      Stop recording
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
export function RecordVideo() {
  const { recorder, live } = useApp();
  const [length, setLength] = useState('');
  const [busy, setBusy] = useState(false);
  const [trouble, setTrouble] = useState('');
  const video = recorder.state?.video;
  const begin = () => {
    setBusy(true);
    setTrouble('');
    void api
      .recordVideo(length ? Number(length) : undefined)
      .then(
        (state) => {
          recorder.tell(state);
          live.note('Recording started');
        },
        (e: unknown) => setTrouble(said(e)),
      )
      .finally(() => setBusy(false));
  };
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
