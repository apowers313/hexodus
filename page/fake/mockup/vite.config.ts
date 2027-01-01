// Makes robot3d.js, one module without outside addresses, for the clickable mockups of the website:
//   npx vite build -c fake/mockup/vite.config.ts --outDir FOLDER
import { fileURLToPath } from 'node:url';
import { defineConfig } from 'vite';

const here = (name: string) => fileURLToPath(new URL(name, import.meta.url));
export default defineConfig({
  resolve: { alias: { 'node:fs': here('files.ts') } },
  define: { 'process.env.NODE_ENV': '"production"' },
  publicDir: false,
  build: {
    target: 'es2023',
    emptyOutDir: false,
    rolldownOptions: { output: { codeSplitting: false } },
    lib: { entry: here('robot3d.ts'), formats: ['es'], fileName: () => 'robot3d.js' },
  },
});
