// Recording a video: the button with its length, and what stands in the bar on every screen while it goes on.
import { useState } from 'react';
import { api } from '../robot/api.ts';
import { clock, endedText } from '../robot/media.ts';
import { useApp } from './app.ts';
import { Button, Seg } from './buttons.tsx';

export function EndVideo({ done }: { done?: () => void }) {
  const { recorder, live } = useApp();
  const [busy, setBusy] = useState(false);
  const end = () => {
    setBusy(true);
    void api
      .endVideo()
      .then(
        (state) => {
          recorder.tell(state);
          live.note('Video saved on the robot');
          done?.();
        },
        (e: unknown) => live.note(e instanceof Error ? e.message : String(e)),
      )
      .finally(() => setBusy(false));
  };
  return (
    <Button look="main" busy={busy} act={end}>
      End video
    </Button>
  );
}

/** "0:12", or "0:12 of 1:00" when it ends by itself before the longest time */
export function videoText(seconds: number, longest: number): string {
  return longest < 1800 ? `${clock(seconds)} of ${clock(longest)}` : clock(seconds);
}

export function RecordVideo({ done }: { done?: () => void }) {
  const { recorder } = useApp();
  const [timed, setTimed] = useState<'open' | 'timed'>('open');
  const [length, setLength] = useState('30');
  const [busy, setBusy] = useState(false);
  const [trouble, setTrouble] = useState('');
  const seconds = recorder.seconds();
  const video = recorder.state?.video;
  if (video && seconds !== undefined)
    return (
      <div className="video">
        <p>
          <i className="reddot" /> Recording video, <b>{videoText(seconds, video.longest)}</b>
        </p>
        {video.waiting && <p className="soft">The camera sends no picture now. The video goes on when it does.</p>}
        <EndVideo done={done} />
      </div>
    );
  const begin = () => {
    const chosen = Number(length);
    if (timed === 'timed' && !(chosen >= 1 && chosen <= 1800)) {
      setTrouble('Choose 1 to 1800 seconds.');
      return;
    }
    setBusy(true);
    setTrouble('');
    void api
      .recordVideo(timed === 'timed' ? chosen : undefined)
      .then(
        (state) => recorder.tell(state),
        (e: unknown) => setTrouble(e instanceof Error ? e.message : String(e)),
      )
      .finally(() => setBusy(false));
  };
  const ended = recorder.state && endedText(recorder.state);
  return (
    <form
      className="video"
      onSubmit={(e) => {
        e.preventDefault();
        begin();
      }}
    >
      <Button submit busy={busy}>
        Record video
      </Button>
      <Seg
        label="Length of the video"
        now={timed}
        choose={setTimed}
        list={[
          { value: 'open', text: 'Until I end it' },
          { value: 'timed', text: 'For a time' },
        ]}
      />
      {timed === 'timed' ? (
        <label>
          <input type="number" min={1} max={1800} step={1} value={length} onChange={(e) => setLength(e.target.value)} />
          seconds
        </label>
      ) : (
        <span className="soft">30 minutes at most</span>
      )}
      {(trouble || ended) && (
        <p className="err" role="alert">
          {trouble || ended}
        </p>
      )}
    </form>
  );
}
