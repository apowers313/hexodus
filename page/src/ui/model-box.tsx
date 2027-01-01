// The places of the model on Home and on Servos. The model itself is fetched when it is opened. When that fails, or when
// the browser cannot show it, Home has its drawing and Servos its tables.
import { type ReactNode, useEffect, useState } from 'react';
import type { Shape } from '../robot/shape.ts';
import { useApp } from './app.ts';
import { BodyPicture } from './body.tsx';

interface Common {
  /** the robot with every part as it looks */
  shape: Shape | undefined;
  /** the browser cannot show it */
  fail: () => void;
}
export interface ModelProps extends Common {
  lit: string;
  setLit: (part: string) => void;
}
export interface ServosModelProps extends Common {
  /** the joint whose servo is marked */
  chosen: string | undefined;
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
      () => here && setWrong("The model couldn't be loaded."),
    );
    return () => {
      here = false;
    };
  }, [look]);
  return { got, wrong, fail: () => setWrong("This browser can't show the model.") };
}
const Loading = () => (
  <p className="noscan" role="status">
    Loading...
  </p>
);

export function ModelBox({ lit, setLit }: Omit<ModelProps, keyof Common>) {
  const { got, wrong, fail } = useModel();
  if (wrong)
    return (
      <>
        <p role="status">{wrong}</p>
        <BodyPicture lit={lit} setLit={setLit} />
      </>
    );
  if (got) return <got.Model shape={got.shape} lit={lit} setLit={setLit} fail={fail} />;
  return (
    <div className="modelbox">
      <Loading />
    </div>
  );
}
export function ServosModelBox({ chosen, children }: Omit<ServosModelProps, keyof Common>) {
  const { got, wrong, fail } = useModel();
  if (got && !wrong)
    return (
      <got.ServosModel shape={got.shape} chosen={chosen} fail={fail}>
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
