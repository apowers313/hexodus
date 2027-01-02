import hooks from 'eslint-plugin-react-hooks';
import { defineConfig, globalIgnores } from 'eslint/config';
import tseslint from 'typescript-eslint';
import noClock from './tools/no-clock.ts';

export default defineConfig(
  globalIgnores(['dist', 'src/contract', '**/*.js']),
  { linterOptions: { noInlineConfig: true } }, // an exception is an entry here, never a comment beside the code
  tseslint.configs.strictTypeChecked,
  { languageOptions: { parserOptions: { projectService: true, tsconfigRootDir: import.meta.dirname } } },
  {
    files: ['src/**/*.{ts,tsx}'],
    plugins: { 'react-hooks': hooks },
    rules: hooks.configs.recommended.rules,
  },
  {
    rules: {
      eqeqeq: 'error',
      '@typescript-eslint/restrict-template-expressions': ['error', { allowNumber: true }],
      '@typescript-eslint/no-confusing-void-expression': ['error', { ignoreArrowShorthand: true }],
    },
  },
  {
    files: ['browser/**', 'simulated/**', 'tests/**', 'fake/**', '*.config.ts'],
    plugins: { page: { rules: { 'no-clock': noClock } } },
    rules: { 'page/no-clock': 'error' },
  },
  {
    // What may use the clock of the computer, and why.
    files: [
      'browser/plain-chrome.ts', // asks a browser that nobody can turn again and again
      'browser/thrown-away.spec.ts', // lets the clock of the page go on in single drawings
      'browser/world.ts', // the waiting itself: each check is made once
      'fake/clock.ts', // the clock that tests turn; for a person it goes with that of the computer
      'fake/robot.ts', // the date of a robot without a server, in the mockups
      'fake/line.ts', // its timers are turned by the tests, and go by themselves in the mockups
      'fake/mockup/**', // a picture for a person, and for robot3d.spec.ts on the time of the page
      'tests/line.ts', // tells the time that the tests turn
      'tests/no-clock.test.ts', // holds what the rule refuses
    ],
    rules: { 'page/no-clock': 'off' },
  },
);
