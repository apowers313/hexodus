// Pictures taken on this page: a file for the person, and a copy in this browser that Media shows.
export interface Picture {
  id: number;
  name: string;
  at: number;
  jpeg: Blob;
}
const open = () =>
  new Promise<IDBDatabase>((done, failed) => {
    const asked = indexedDB.open('rospider-pictures', 1);
    asked.onupgradeneeded = () => asked.result.createObjectStore('pictures', { keyPath: 'id', autoIncrement: true });
    asked.onsuccess = () => done(asked.result);
    asked.onerror = () => failed(new Error('storage'));
  });
async function inStore<T>(mode: IDBTransactionMode, act: (store: IDBObjectStore) => IDBRequest<T>): Promise<T> {
  const base = await open();
  try {
    return await new Promise((done, failed) => {
      const work = base.transaction('pictures', mode);
      const asked = act(work.objectStore('pictures'));
      work.oncomplete = () => done(asked.result);
      work.onabort = () => failed(new Error('storage'));
    });
  } finally {
    base.close();
  }
}
/** "robot-7f3a 2026-12-31 14-05-09.jpg", in the time of this computer */
export function fileName(name: string, at: number): string {
  const day = new Date(at);
  const two = (n: number) => String(n).padStart(2, '0');
  const date = [day.getFullYear(), two(day.getMonth() + 1), two(day.getDate())].join('-');
  const time = [day.getHours(), day.getMinutes(), day.getSeconds()].map(two).join('-');
  return `${name.replace(/[^\w -]/g, '')} ${date} ${time}.jpg`;
}
/** Puts a file into the downloads of this browser. */
export function download(url: string, file: string) {
  const link = document.createElement('a');
  link.href = url;
  link.download = file;
  link.click();
}

// Bytes and not a Blob: one browser cannot keep a Blob in a private window.
type Kept = Omit<Picture, 'jpeg'> & { bytes: ArrayBuffer };
export const keepPicture = (bytes: ArrayBuffer) =>
  inStore('readwrite', (s) => s.add({ name: 'Picture', at: Date.now(), bytes } satisfies Omit<Kept, 'id'>));
export const listPictures = async (): Promise<Picture[]> =>
  (await inStore<Kept[]>('readonly', (s) => s.getAll() as IDBRequest<Kept[]>))
    .reverse()
    .map(({ bytes, ...rest }) => ({ ...rest, jpeg: new Blob([bytes], { type: 'image/jpeg' }) }));
export const renamePicture = async (picture: Picture, name: string) => {
  const { id, at, jpeg } = picture;
  const bytes = await jpeg.arrayBuffer();
  await inStore('readwrite', (s) => s.put({ id, at, name, bytes } satisfies Kept));
};
export const deletePicture = (id: number) => inStore('readwrite', (s) => s.delete(id));
