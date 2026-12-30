// Pictures taken on this page. They are kept in this browser and nowhere else.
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
