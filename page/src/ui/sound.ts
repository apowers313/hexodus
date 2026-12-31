// Short sounds of the page. A browser allows them from the first click or key on.
type Name = 'stopped' | 'unconfirmed' | 'lost' | 'taken' | 'caution' | 'warning';
/** frequency in hertz and length in seconds, one after the other; 0 is a rest */
const TUNES: Record<Name, [number, number][]> = {
  stopped: [[660, 0.09], [440, 0.14]],
  unconfirmed: [[950, 0.16], [0, 0.05], [950, 0.16], [0, 0.05], [950, 0.16]],
  lost: [[500, 0.12], [380, 0.12], [280, 0.2]],
  taken: [[700, 0.08], [0, 0.04], [500, 0.16]],
  caution: [[760, 0.12]],
  warning: [[880, 0.14], [660, 0.14], [880, 0.14], [660, 0.2]],
}; // prettier-ignore
// Made while the page loads: Firefox stands still for that long, and a first press would reach the robot too late.
// Without one, or where it fails, the page works as ever and its sound is off.
let context: AudioContext | undefined;
try {
  context = new AudioContext();
} catch {
  // no sound
}
let pressed = false;

export const soundOn = () => context !== undefined && localStorage.getItem('sound') !== 'off';
export const setSound = (on: boolean) => localStorage.setItem('sound', on ? 'on' : 'off');
function wake() {
  pressed = true;
  if (context?.state === 'suspended') context.resume().catch(() => undefined);
}
for (const kind of ['pointerdown', 'keydown']) addEventListener(kind, wake, { once: true });

export function play(name: Name) {
  if (!context || !pressed || !soundOn()) return;
  let at = context.currentTime;
  for (const [pitch, length] of TUNES[name]) {
    if (pitch) {
      const tone = context.createOscillator();
      const loud = context.createGain();
      tone.frequency.value = pitch;
      loud.gain.setValueAtTime(0.0001, at);
      loud.gain.linearRampToValueAtTime(0.12, at + 0.01);
      loud.gain.linearRampToValueAtTime(0.0001, at + length);
      tone.connect(loud).connect(context.destination);
      tone.start(at);
      tone.stop(at + length);
    }
    at += length;
  }
}
