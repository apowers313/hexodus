// The three meters of the bar, on every screen: charge of the battery, strength of the Wi-Fi, tilt of the body.
import { deg } from '../robot/words.ts';
import { batteryText, NONE, networkText, tiltText, type Topic } from './values.tsx';
import { type App, useApp } from './app.ts';

type Item = (topic: Topic, look: string, inner: React.ReactNode, label?: string) => React.ReactNode;

const BatteryMark = ({ charge }: { charge: number | undefined }) => (
  <svg className="sign wide" viewBox="0 0 26 16" aria-hidden="true">
    <rect x="1" y="3" width="21" height="10" rx="1.6" fill="none" stroke="currentColor" strokeWidth="1.6" />
    <path d="M24 6.2v3.6" stroke="currentColor" strokeWidth="2.2" />
    <rect x="3" y="5" width={(17 * (charge ?? 0)) / 100} height="6" fill="currentColor" />
  </svg>
);
/** Arcs, because the bars beside it stand for the connection of this page. */
const WifiMark = ({ bars }: { bars: number }) => (
  <svg className="sign wide" viewBox="0 0 22 16" aria-hidden="true">
    <circle cx="11" cy="13.4" r="1.9" fill="currentColor" opacity={bars > 0 ? 1 : 0.3} />
    {[4.4, 8, 11.6].map((r, i) => {
      const side = r * Math.SQRT1_2;
      return (
        <path key={r} d={`M${11 - side} ${13.4 - side}A${r} ${r} 0 0 1 ${11 + side} ${13.4 - side}`} fill="none"
          stroke="currentColor" strokeWidth="2.2" opacity={bars > i + 1 ? 1 : 0.3} />
      ); // prettier-ignore
    })}
  </svg>
);
/** A bubble level seen from above, front at the top: the bubble goes to the higher side. */
const TiltMark = ({ tilt: [roll, pitch] }: { tilt: readonly [number, number] }) => {
  const far = Math.hypot(roll, pitch);
  const away = far && Math.min(4.2, (deg(far) * 4.2) / 20) / far; // at the rim from 20 degrees on
  return (
    <svg className="sign" viewBox="0 0 16 16" aria-hidden="true">
      <circle cx="8" cy="8" r="7" fill="none" stroke="currentColor" strokeWidth="1.5" />
      <circle cx={8 - roll * away} cy={8 + pitch * away} r="2.4" fill="currentColor" />
    </svg>
  );
};

const wrong = ({ faultList }: App, part: string) => (faultList.some((f) => f.parts.includes(part)) ? 'amber' : '');

export function Meters({ item }: { item: Item }) {
  const app = useApp();
  const { info, state } = app;
  const network = app.computer()?.network;
  const battery = batteryText(app);
  const tilt = tiltText(app);
  return (
    <>
      {info.battery &&
        item('battery', `bt ${wrong(app, 'battery')}`, <><BatteryMark charge={battery === NONE ? undefined : state?.battery.charge} />{battery}</>, `Battery ${battery}`)}
      {network?.bars !== undefined &&
        item('network', 'wf', <WifiMark bars={network.bars} />, `Wi-Fi ${networkText(network)}`)}
      {state?.tilt && tilt !== NONE &&
        item('tilt', `tl ${wrong(app, 'tilt')}`, <><TiltMark tilt={state.tilt} />{tilt}</>, `Tilt ${tilt}`)}
    </>
  ); // prettier-ignore
}
