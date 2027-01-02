// This device: what this browser keeps for itself, and its name.
import { useState } from 'react';
import { api } from '../../robot/api.ts';
import { upper } from '../../robot/words.ts';
import { useApp } from '../../ui/app.ts';
import { useAsked } from '../../ui/asked.ts';
import { Button, Seg } from '../../ui/buttons.tsx';
import { Box, Row, Rows, SwitchRow, TypedRow } from '../../ui/form.tsx';
import { awakeOn, DRIVING, kept, type Look, look, setAwake, setLook } from '../../ui/look.ts';
import { setSound, soundOn } from '../../ui/sound.ts';
import { useInstall } from '../../ui/install.ts';

export const askSession = () => api.session();
const DRIVES = [
  ['controls', 'Home controls'],
  ['walkJoystick', 'Walk joystick'],
  ['armJoysticks', 'Arm joysticks'],
] as const;

export function Device() {
  const { view, info } = useApp();
  const [, draw] = useState(0);
  const [session, again] = useAsked(askSession);
  const install = useInstall();
  const now = look();
  const then = (change: () => void) => {
    change();
    draw((n) => n + 1);
  };
  const change = (next: Partial<Look>) => then(() => setLook({ ...now, ...next }));
  return (
    <Box title="This device">
      <Rows>
        <TypedRow
          name="Device name"
          value={session?.computer ?? view.hello?.name ?? ''}
          maxLength={40}
          check={(text) => (text ? '' : 'Enter a name')}
          save={(text) => api.computerName(text).then(again)}
        />
        <Row name="Appearance">
          <Seg
            label="Appearance"
            now={now.theme}
            choose={(theme) => change({ theme })}
            list={[
              { value: 'auto', text: 'Auto' },
              { value: 'light', text: 'Light' },
              { value: 'dark', text: 'Dark' },
            ]}
          />
        </Row>
        <SwitchRow label="Increase contrast" on={now.contrast} set={(contrast) => change({ contrast })} />
        <Row name="Text size">
          <Seg
            label="Text size"
            now={now.text}
            choose={(text) => change({ text })}
            list={[
              { value: 'normal', text: 'Normal' },
              { value: 'large', text: 'Large' },
            ]}
          />
        </Row>
        <SwitchRow label="Sound" on={soundOn()} set={(on) => then(() => setSound(on))} />
        {info.actions.includes('walk') &&
          DRIVES.map(([key, title]) => (
            <Row name={title} key={key}>
              <Seg
                label={title}
                now={kept<string>(key, DRIVING[key])}
                choose={(value) => then(() => localStorage.setItem(key, value))}
                list={DRIVING[key].map((value: string) => ({ value, text: upper(value) }))}
              />
            </Row>
          ))}
        <SwitchRow label="Keep screen awake" on={awakeOn()} set={(on) => then(() => setAwake(on))} />
        {install && (
          <Row name="Install as an app">
            <Button act={install}>Install...</Button>
          </Row>
        )}
      </Rows>
    </Box>
  );
}
