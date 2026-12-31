import react from '@vitejs/plugin-react';
import { defineConfig } from 'vitest/config';

// `npm run fake` serves a robot that is only a program; ROSPIDER_ADDRESS names another one, for example a simulated robot.
const robot = process.env.ROSPIDER_ADDRESS ?? 'http://127.0.0.1:9710';

export default defineConfig({
  plugins: [react()],
  build: { target: 'es2023', assetsInlineLimit: 0, modulePreload: { polyfill: false } },
  server: {
    host: '127.0.0.1',
    port: 9711,
    proxy: { '/api': { target: robot, ws: true, changeOrigin: true, secure: false, headers: { origin: robot } } },
  },
  test: { include: ['tests/**/*.test.ts'], testTimeout: 60_000 },
});
