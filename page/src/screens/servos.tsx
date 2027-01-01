// Servos: the legs and the arm, each as a tab.
import { jointOf } from '../robot/words.ts';
import { useApp } from '../ui/app.ts';
import { Tabs } from '../ui/tabs.tsx';
import { limbOf, servosName, servosOf, warmest } from '../ui/values.tsx';
import { Legs } from './legs.tsx';
import { Limb } from './limb.tsx';

export function Servos({ joint }: { joint: string }) {
  const app = useApp();
  const { info, faultList, go } = app;
  const parts = { legs: servosOf(app), arm: limbOf(app) };
  const failed = faultList.flatMap((f) => f.parts).find((name) => jointOf(info, name));
  const arm = !parts.legs.length || jointOf(info, joint || failed)?.direct === true;
  const open = (part: 'legs' | 'arm') => {
    const one = parts[part].find((s) => s.joint.name === failed) ?? warmest(app, parts[part]);
    if (one) go(`/servos/${one.joint.name}`);
  };
  return (
    <>
      {parts.legs.length > 0 && parts.arm.length > 0 && (
        <Tabs title label="Servos" now={arm ? 'arm' : 'legs'} choose={open}
          list={[{ value: 'legs', text: servosName(app) }, { value: 'arm', text: 'Arm' }]} />
      )}
      {arm ? <Limb joint={joint} /> : <Legs joint={joint} />}
    </>
  ); // prettier-ignore
}
