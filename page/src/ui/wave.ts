// A chime of the robot as a sound file. An iPad in silent mode plays a file, but none of the tones of sound.ts.
const RATE = 22050;

/** `notes`: when each begins, hertz, seconds. */
export function wave(notes: [number, number, number][]): ArrayBuffer {
  const [begin = 0, , last = 0] = notes.at(-1) ?? [];
  const count = Math.ceil((begin + last) * RATE);
  const file = new DataView(new ArrayBuffer(44 + 2 * count));
  const text = (at: number, word: string) => {
    for (let i = 0; i < word.length; i++) file.setUint8(at + i, word.charCodeAt(i));
  };
  text(0, 'RIFF');
  file.setUint32(4, 36 + 2 * count, true);
  text(8, 'WAVEfmt ');
  file.setUint32(16, 16, true);
  file.setUint16(20, 1, true); // plain numbers
  file.setUint16(22, 1, true); // one channel
  file.setUint32(24, RATE, true);
  file.setUint32(28, 2 * RATE, true);
  file.setUint16(32, 2, true);
  file.setUint16(34, 16, true);
  text(36, 'data');
  file.setUint32(40, 2 * count, true);
  for (const [at, hertz, seconds] of notes) {
    const from = Math.round(at * RATE);
    const length = Math.floor(seconds * RATE);
    for (let i = 0; i < length && from + i < count; i++) {
      const turn = (2 * Math.PI * hertz * i) / RATE;
      // the overtones of a buzzer, soft at both ends so that it does not click
      const tone = Math.sin(turn) + Math.sin(3 * turn) / 3 + Math.sin(5 * turn) / 5;
      file.setInt16(44 + 2 * (from + i), 12000 * Math.min(1, i / 48, (length - i) / 48) * tone, true);
    }
  }
  return file.buffer;
}
