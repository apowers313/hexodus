// The place of the model on Home. The model itself is fetched when it is opened, and the drawing stands in for it when
// that fails or when the browser cannot show it.
import { type ComponentType, useEffect, useState } from 'react';
import { BodyPicture } from './body.tsx';

export interface ModelProps {
  lit: string;
  setLit: (part: string) => void;
  /** the browser cannot show it */
  fail: () => void;
}
export function ModelBox({ lit, setLit }: Omit<ModelProps, 'fail'>) {
  const [Model, setModel] = useState<ComponentType<ModelProps>>();
  const [wrong, setWrong] = useState('');
  useEffect(() => {
    let here = true;
    import('./model.tsx').then(
      (file) => here && setModel(() => file.Model),
      () => here && setWrong("The model couldn't be loaded."),
    );
    return () => {
      here = false;
    };
  }, []);
  if (wrong)
    return (
      <>
        <p role="status">{wrong}</p>
        <BodyPicture lit={lit} setLit={setLit} />
      </>
    );
  if (Model) return <Model lit={lit} setLit={setLit} fail={() => setWrong("This browser can't show the model.")} />;
  return (
    <div className="modelbox">
      <p className="noscan" role="status">
        Loading...
      </p>
    </div>
  );
}
