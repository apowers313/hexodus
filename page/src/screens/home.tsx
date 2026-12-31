import { useState } from 'react';
import { useApp } from '../ui/app.ts';
import { NextStep } from '../ui/banner.tsx';
import { BodyPicture } from '../ui/body.tsx';
import { LinkRow, Seg } from '../ui/buttons.tsx';
import { Temperatures } from '../ui/heat.tsx';
import { ModelBox } from '../ui/model-box.tsx';
import { PartsList } from '../ui/values.tsx';

export const timeText = (at: number) => {
  const day = new Date(at);
  const today = new Date().toDateString() === day.toDateString();
  const time = day.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', hour12: false });
  return today ? time : `${day.toLocaleDateString([], { weekday: 'long' })} ${time}`;
};

export function Home() {
  const { faultList, history, info, shape, choices, choose } = useApp();
  const warm = info.legs.length > 0 && info.joints.some((j) => j.temperature);
  const solid = !!shape?.visuals.length;
  const [lit, setLit] = useState('');
  const seen = history.ended.length + faultList.length;
  return (
    <div className="home">
      <div className="left">
        {(warm || solid) && (
          <div>
            <Seg
              label="What the drawing shows"
              now={choices.home}
              choose={(home) => choose({ home })}
              list={[
                { value: 'parts', text: 'Parts' },
                ...(warm ? [{ value: 'heat' as const, text: 'Temperatures' }] : []),
                ...(solid ? [{ value: 'model' as const, text: 'Model' }] : []),
              ]}
            />
          </div>
        )}
        {warm && choices.home === 'heat' ? (
          <Temperatures />
        ) : solid && choices.home === 'model' ? (
          <ModelBox lit={lit} setLit={setLit} />
        ) : (
          <BodyPicture lit={lit} setLit={setLit} />
        )}
        <NextStep />
      </div>
      <div className="right">
        <PartsList lit={lit} setLit={setLit} />
        <section className="block">
          <LinkRow
            label="Faults"
            value={
              faultList.length
                ? `${faultList.length} active`
                : seen
                  ? `${seen} since this page opened`
                  : 'None since this page opened'
            }
            to="/faults"
          />
          <LinkRow label="Safety rules" to="/settings/rules" />
        </section>
        {history.log.length > 0 && (
          <section className="block">
            <h2>Recent activity</h2>
            {history.log.slice(0, 2).map((e, i) => (
              <LinkRow key={`${e.at} ${i}`} label={e.text} value={timeText(e.at)} to="/log" />
            ))}
          </section>
        )}
      </div>
    </div>
  );
}
