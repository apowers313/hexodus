// The places of the model: on the screen Robot, and in the panel Robot of Home. The model itself is fetched when it is opened. When
// that fails, or when the browser cannot show it, a sentence stands there; the screen has its tables.
import { type ReactNode, useEffect, useState } from 'react';
import type { Shape } from '../robot/shape.ts';
import { useApp } from './app.ts';

export interface Common {
  /** the robot with every part as it looks */
  shape: Shape | undefined;
  /** the browser cannot show it */
  fail: () => void;
}
export interface PanelModelProps extends Common {
  /** the panel is large enough to lead the hand in it */
  leads: boolean;
  /** the connection is lost: the robot stays as it was last */
  old: boolean;
}
export interface ServosModelProps extends Common {
  /** the joint whose servo is marked */
  chosen: string | undefined;
  choose: (joint: string | undefined) => void;
  /** what stands directly under the picture */
  children: ReactNode;
}
function useModel() {
  const { look } = useApp();
  const [got, setGot] = useState<typeof import('./model.tsx') & { shape: Shape | undefined }>();
  const [wrong, setWrong] = useState('');
  useEffect(() => {
    let here = true;
    Promise.all([import('./model.tsx'), look()]).then(
      ([parts, shape]) => here && setGot({ ...parts, shape }),
      () => here && setWrong("Couldn't load the model."),
    );
    return () => {
      here = false;
    };
  }, [look]);
  return { got, wrong, fail: () => setWrong("This browser can't display the 3D model.") };
}
const Loading = () => (
  <p className="noscan" role="status">
    Loading...
  </p>
);

export function PanelModelBox({ leads, old }: Omit<PanelModelProps, keyof Common>) {
  const { got, wrong, fail } = useModel();
  if (got && !wrong) return <got.PanelModel shape={got.shape} leads={leads} old={old} fail={fail} />;
  return <div className="pbody">{wrong ? <p className="noscan">{wrong}</p> : <Loading />}</div>;
}
export function ServosModelBox({ chosen, choose, children }: Omit<ServosModelProps, keyof Common>) {
  const { got, wrong, fail } = useModel();
  if (got && !wrong)
    return (
      <got.ServosModel shape={got.shape} chosen={chosen} choose={choose} fail={fail}>
        {children}
      </got.ServosModel>
    );
  return (
    <>
      <div className="stagebox">{wrong ? <p className="noscan">{wrong}</p> : <Loading />}</div>
      {children}
    </>
  );
}
