// The place of the model on Home. The model itself is fetched when it is opened, and the drawing stands in for it when
// that fails or when the browser cannot show it.
import { type ComponentType, useEffect, useState } from 'react';
import type { Shape } from '../robot/shape.ts';
import { useApp } from './app.ts';
import { BodyPicture } from './body.tsx';

export interface ModelProps {
  lit: string;
  setLit: (part: string) => void;
  /** the robot with every part as it looks */
  shape: Shape | undefined;
  /** the browser cannot show it */
  fail: () => void;
}
export function ModelBox({ lit, setLit }: Omit<ModelProps, 'fail' | 'shape'>) {
  const { look } = useApp();
  const [got, setGot] = useState<{ Model: ComponentType<ModelProps>; shape: Shape | undefined }>();
  const [wrong, setWrong] = useState('');
  useEffect(() => {
    let here = true;
    Promise.all([import('./model.tsx'), look()]).then(
      ([{ Model }, shape]) => here && setGot({ Model, shape }),
      () => here && setWrong("The model couldn't be loaded."),
    );
    return () => {
      here = false;
    };
  }, [look]);
  if (wrong)
    return (
      <>
        <p role="status">{wrong}</p>
        <BodyPicture lit={lit} setLit={setLit} />
      </>
    );
  if (got)
    return (
      <got.Model
        shape={got.shape}
        lit={lit}
        setLit={setLit}
        fail={() => setWrong("This browser can't show the model.")}
      />
    );
  return (
    <div className="modelbox">
      <p className="noscan" role="status">
        Loading...
      </p>
    </div>
  );
}
