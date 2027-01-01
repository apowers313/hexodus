// Taking a photo, and recording a video: one button that starts and ends it.
import { useState } from 'react';
import { api } from '../robot/api.ts';
import { blind } from '../robot/words.ts';
import { useApp } from './app.ts';
import { said } from './asked.ts';
import { Button } from './buttons.tsx';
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

function useRecord(say: (trouble: string) => void) {
  const { recorder, live } = useApp();
  const [busy, setBusy] = useState(false);
  const begin = () => {
    setBusy(true);
    void api
      .recordVideo()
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
/** Both in the rows of Home, where a short note says what went wrong. They keep their place, also without a connection. */
export function Recorders() {
  const { live, view } = useApp();
  const note = (text: string) => live.note(text);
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
