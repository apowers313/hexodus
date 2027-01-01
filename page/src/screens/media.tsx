// Pictures and videos on the robot: one list, and the chosen one beside it.
import { useCallback, useEffect, useState } from 'react';
import type { MediaFile, MediaList } from '../contract/http.ts';
import { api } from '../robot/api.ts';
import { clock, coverUrl, fileName, fileUrl, megabytes, whenText } from '../robot/media.ts';
import { useApp } from '../ui/app.ts';
import { Button } from '../ui/buttons.tsx';
import { cameraOf } from '../ui/pictures.tsx';
import { Facts, FarEnd } from '../ui/table.tsx';
import { RecordVideo } from '../ui/video.tsx';
import './media.css';

const kindText = (file: MediaFile) => (file.kind === 'video' ? 'Video' : 'Picture');
const messageOf = (e: unknown) => (e instanceof Error ? e.message : String(e));

/** `name`: the one that is shown, from the address; without one the newest */
export function Media({ name }: { name: string }) {
  const { live, confirm, info, recorder, go } = useApp();
  const [list, setList] = useState<MediaList>();
  const [trouble, setTrouble] = useState('');
  const [ticked, setTicked] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const load = useCallback(
    () =>
      api.media().then(
        (now) => {
          setList(now);
          setTrouble('');
          return now.files;
        },
        (e: unknown) => {
          setTrouble(messageOf(e));
          return undefined;
        },
      ),
    [],
  );
  // also when a video begins or ends, here or elsewhere
  const now = recorder.state?.video?.name;
  useEffect(() => {
    void load();
  }, [load, now]);

  const files = list?.files ?? [];
  const one = name ? files.find((f) => f.name === name) : files[0];
  const show = (file: MediaFile) => go(`/media/${file.name}`);
  const picked = files.filter((f) => ticked.includes(f.name) && f.name !== now);
  const take = () => {
    setBusy(true);
    void api
      .takePicture()
      .then(
        async (file) => {
          await load();
          show(file);
        },
        (e: unknown) => setTrouble(messageOf(e)),
      )
      .finally(() => setBusy(false));
  };
  const remove = (near: HTMLElement, gone: MediaFile[]) => {
    const [first] = gone;
    if (!first) return;
    const what = gone.length > 1 ? `these ${gone.length}` : `this ${kindText(first).toLowerCase()}`;
    confirm(near, { title: `Delete ${what}?`, text: "It is deleted from the robot and can't be brought back.", yes: 'Delete', danger: true }, () => {
      void Promise.allSettled(gone.map((f) => api.deleteMedia(f.name))).then(async (results) => {
        const failed = results.find((r) => r.status === 'rejected');
        if (!failed) live.note('Deleted');
        setTicked([]);
        const [left] = (await load()) ?? [];
        if (left && gone.some((f, i) => f === one && results[i]?.status === 'fulfilled')) show(left);
        if (failed) setTrouble(messageOf(failed.reason)); // after the list, which takes older troubles away
      });
    });
  }; // prettier-ignore

  return (
    <div className="split media">
      <div className="tools">
        {cameraOf(info) && (
          <>
            <Button look="main" busy={busy} act={take}>
              Take picture
            </Button>
            <RecordVideo />
          </>
        )}
        <span className="end soft">
          {list && `Kept on the robot. Space for ${megabytes(list.room)} more.`}
        </span>
      </div>
      <section className="list" aria-label="Pictures and videos">
        {trouble && (
          <p className="err" role="alert">
            {trouble}
          </p>
        )}
        {files.length > 0 ? (
          <>
            <div className="picks">
              <label>
                <input
                  type="checkbox"
                  checked={picked.length > 0 && picked.length === files.filter((f) => f.name !== now).length}
                  onChange={(e) => setTicked(e.target.checked ? files.map((f) => f.name) : [])}
                />
                All
              </label>
              {picked.length > 0 && (
                <FarEnd>
                  <Button look="danger" act={(el) => remove(el, picked)}>
                    {`Delete ${picked.length}...`}
                  </Button>
                </FarEnd>
              )}
            </div>
            <ul className="lines">
              {files.map((f) => (
                <li className="line" key={f.name} aria-current={f === one ? 'true' : undefined}>
                  <label className="tick">
                    <input
                      type="checkbox"
                      aria-label={`Select ${kindText(f)} ${whenText(f.time)}`}
                      disabled={f.name === now}
                      checked={ticked.includes(f.name) && f.name !== now}
                      onChange={(e) =>
                        setTicked((old) => (e.target.checked ? [...old, f.name] : old.filter((n) => n !== f.name)))
                      }
                    />
                  </label>
                  <button type="button" onClick={() => show(f)}>
                    <img src={coverUrl(f.name)} alt="" loading="lazy" width={80} height={50} />
                    <span>{f.name === now ? 'Video, being recorded' : kindText(f)}</span>
                    <span className="soft">{f.seconds === undefined ? '' : clock(f.seconds)}</span>
                    <time>{whenText(f.time)}</time>
                  </button>
                </li>
              ))}
            </ul>
          </>
        ) : (
          !trouble && <p className="none">{list ? 'Nothing saved yet' : 'Loading...'}</p>
        )}
      </section>
      {!one && files.length > 0 && <p className="detail">This robot has no such picture or video</p>}
      {one && (
        <section className="detail" aria-label="Chosen">
          <h2>{`${kindText(one)} ${whenText(one.time)}`}</h2>
          <Shown key={one.name} file={one} recording={one.name === now} />
          {one.name !== now && (
            <>
              <Facts
                list={[
                  ...(one.seconds === undefined ? [] : [['Length', clock(one.seconds)] as const]),
                  ['Size', megabytes(one.bytes)],
                  ['File', one.name],
                ]}
              />
              {!one.time && <p>{"The robot's clock was not set then, so the time is not known. The order is right."}</p>}
              <div className="two">
                <a className="b main" href={fileUrl(one.name)} download={fileName(info.name, one)}>
                  <b>Download</b>
                </a>
                <FarEnd>
                  <Button look="danger" act={(el) => remove(el, [one])}>
                    Delete...
                  </Button>
                </FarEnd>
              </div>
            </>
          )}
        </section>
      )}
    </div>
  ); // prettier-ignore
}

function Shown({ file, recording }: { file: MediaFile; recording: boolean }) {
  const [failed, setFailed] = useState(false);
  if (recording) return <p>This video is being recorded now. It can be played when it has ended.</p>;
  if (failed) return <p className="err">This browser can't show it. Download it, or check the connection.</p>;
  return (
    <div className="shot">
      {file.kind === 'video' ? (
        <video
          src={fileUrl(file.name)}
          poster={coverUrl(file.name)}
          controls
          playsInline
          preload="metadata"
          onError={() => setFailed(true)}
        />
      ) : (
        <img src={fileUrl(file.name)} alt={`Taken at ${whenText(file.time)}`} onError={() => setFailed(true)} />
      )}
    </div>
  );
}
