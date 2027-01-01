// Photos and videos on the robot, as small pictures or as a list. The chosen one stands beside them; in a narrow window it
// opens over them.
import { useEffect, useState } from 'react';
import type { MediaFile, MediaList } from '../contract/http.ts';
import { api } from '../robot/api.ts';
import { coverUrl, endedText, fileName, fileUrl, lengthText, whenText } from '../robot/media.ts';
import { bytes } from '../robot/meters.ts';
import { useApp } from '../ui/app.ts';
import { said, useAsked } from '../ui/asked.ts';
import { Button, Seg } from '../ui/buttons.tsx';
import { useMedia } from '../ui/look.ts';
import { Over } from '../ui/over.tsx';
import { Sign } from '../ui/signs.tsx';
import { Facts, FarEnd } from '../ui/table.tsx';
import './media.css';

const kindText = (file: MediaFile) => (file.kind === 'video' ? 'Video' : 'Photo');
const askMedia = () => api.media();

/** `name`: the one that is shown, from the address; without one the newest, and in a narrow window none */
export function Media({ name }: { name: string }) {
  const { live, confirm, recorder, go } = useApp();
  // another page or a program takes pictures, too
  const [list, again, unread] = useAsked<MediaList>(askMedia, 5000);
  const [trouble, setTrouble] = useState('');
  const [ticked, setTicked] = useState<string[]>([]);
  const [deleted, setDeleted] = useState<string[]>([]); // not shown until the next list comes

  const [as, setAs] = useState(() => (localStorage.getItem('media') === 'list' ? 'list' : 'grid'));
  const narrow = useMedia('(max-width: 760px)');
  const now = recorder.state?.video?.name;
  useEffect(again, [again, now]); // a video began or ended

  const files = (list?.files ?? []).filter((f) => !deleted.includes(f.name));
  const one = name ? files.find((f) => f.name === name) : narrow ? undefined : files[0];
  const show = (file: MediaFile) => go(`/media/${file.name}`);
  const picked = files.filter((f) => ticked.includes(f.name) && f.name !== now);
  const remove = (near: HTMLElement, gone: MediaFile[]) => {
    const [first] = gone;
    if (!first) return;
    const what = gone.length > 1 ? `${gone.length} items` : kindText(first).toLowerCase();
    confirm(near, { title: `Delete ${what}?`, text: "This can't be undone.", yes: 'Delete', danger: true }, () => {
      setTrouble('');
      void Promise.allSettled(gone.map((f) => api.deleteMedia(f.name))).then((results) => {
        const failed = results.find((r) => r.status === 'rejected');
        if (failed) setTrouble(said(failed.reason));
        else live.note('Deleted');
        setTicked([]);
        const names = gone.filter((_, i) => results[i]?.status === 'fulfilled').map((f) => f.name);
        setDeleted((old) => [...old, ...names]);
        if (one && names.includes(one.name)) go('/media');
        again();
      });
    });
  }; // prettier-ignore
  const tick = (f: MediaFile) => (
    <label className="tick" onClick={(e) => e.stopPropagation()}>
      <input
        type="checkbox"
        aria-label={`Select ${kindText(f)} ${whenText(f.time)}`}
        disabled={f.name === now}
        checked={ticked.includes(f.name) && f.name !== now}
        onChange={(e) => setTicked((old) => (e.target.checked ? [...old, f.name] : old.filter((n) => n !== f.name)))}
      />
    </label>
  );
  const wrong = trouble || unread;
  const ended = recorder.state && !now && endedText(recorder.state);
  const chosen = one && <Chosen key={one.name} file={one} recording={one.name === now} remove={remove} />;
  return (
    <div className="media">
      <div className="headrow">
        <h1>Media</h1>
        {list && (
          <span className="storage">
            <small>Storage</small> {bytes(list.room)} free
          </span>
        )}
      </div>
      {ended && <p className="soft">{ended}</p>}
      {wrong && (
        <p className="err" role="alert">
          {wrong}
        </p>
      )}
      {files.length === 0 && !wrong && <p className="soft">{list ? 'No photos or videos' : 'Loading...'}</p>}
      {files.length > 0 && (
        <div className="acts">
          <Seg
            label="Show as"
            now={as}
            choose={(value) => {
              localStorage.setItem('media', value);
              setAs(value);
            }}
            list={[
              { value: 'grid', text: 'Grid' },
              { value: 'list', text: 'List' },
            ]}
          />
          {picked.length > 0 && (
            <>
              <Button act={() => setTicked(files.map((f) => f.name))}>Select all</Button>
              <FarEnd>
                <Button look="danger" act={(el) => remove(el, picked)}>{`Delete ${picked.length}...`}</Button>
              </FarEnd>
            </>
          )}
        </div>
      )}
      {name && list && !one && <p role="status">Photo or video not found</p>}
      <div className="med">
        {files.length > 0 && (
          <section aria-label="Photos and videos">
            {as === 'grid' ? (
              <ul className="thumbs">
                {files.map((f) => (
                  <li key={f.name} aria-current={f === one ? 'true' : undefined}>
                    <button type="button" aria-label={`${kindText(f)}, ${whenText(f.time)}`} onClick={() => show(f)}>
                      <span className="pic">
                        <img src={coverUrl(f.name)} alt="" loading="lazy" />
                        {f.kind === 'video' && (
                          <span className="len">
                            <Sign name="video" /> {f.name === now ? 'Recording...' : f.seconds !== undefined && lengthText(f.seconds)}
                          </span>
                        )}
                      </span>
                      <small>{whenText(f.time)}</small>
                    </button>
                    {tick(f)}
                  </li>
                ))}
              </ul>
            ) : (
              <div className="tbl">
                <table className="t" aria-label="Photos and videos">
                  <thead>
                    <tr>
                      <td />
                      <th scope="col">Kind</th>
                      <th scope="col">Taken</th>
                      <th scope="col" className="n">Length</th>
                      <th scope="col" className="n">Size</th>
                    </tr>
                  </thead>
                  <tbody>
                    {files.map((f) => (
                      <tr className="press" key={f.name} aria-current={f === one ? 'true' : undefined} onClick={() => show(f)}>
                        <td>{tick(f)}</td>
                        <th scope="row"><button type="button">{kindText(f)}</button></th>
                        <td>{whenText(f.time)}</td>
                        <td className="n">{f.name === now ? 'Recording...' : f.seconds === undefined ? '-' : lengthText(f.seconds)}</td>
                        <td className="n">{f.name === now ? '-' : bytes(f.bytes)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>
        )}
        {chosen && !narrow && <section className="box" aria-label="Selected">{chosen}</section>}
      </div>
      {chosen && narrow && (
        <Over label={`${kindText(one)}, ${whenText(one.time)}`} away={() => go('/media')}>
          {chosen}
          <div className="acts">
            <FarEnd>
              <Button act={() => go('/media')}>Close</Button>
            </FarEnd>
          </div>
        </Over>
      )}
    </div>
  ); // prettier-ignore
}

interface One {
  file: MediaFile;
  recording: boolean;
  remove: (near: HTMLElement, gone: MediaFile[]) => void;
}
function Chosen({ file, recording, remove }: One) {
  const { info } = useApp();
  return (
    <>
      <Shown file={file} recording={recording} />
      <Facts
        list={[
          ['Kind', kindText(file)],
          ['Taken', whenText(file.time)],
          ...(file.seconds === undefined || recording ? [] : [['Length', lengthText(file.seconds)] as const]),
          ...(recording ? [] : [['Size', bytes(file.bytes)] as const]),
          ['File', file.name],
        ]}
      />
      {!file.time && <p className="soft">Time unknown: the robot's clock was not set.</p>}
      {!recording && (
        <div className="acts">
          <a className="b main" href={fileUrl(file.name)} download={fileName(info.name, file)}>
            <b>
              <Sign name="download" /> Download
            </b>
          </a>
          <FarEnd>
            <Button look="danger" act={(el) => remove(el, [file])}>
              Delete...
            </Button>
          </FarEnd>
        </div>
      )}
    </>
  );
}
function Shown({ file, recording }: { file: MediaFile; recording: boolean }) {
  const [failed, setFailed] = useState(false);
  if (recording) return <p>Recording in progress. You can play it when it ends.</p>;
  if (failed) return <p className="err">Can't show this here. Download it instead, or check the connection.</p>;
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
