import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

const api = process.env.DASHBOARD_API ?? 'http://127.0.0.1:5310';

export default defineConfig({
  root: import.meta.dirname,
  plugins: [react()],
  build: { outDir: 'dist', emptyOutDir: true, chunkSizeWarningLimit: 900 },
  server: { port: 5173 + 137, proxy: { '/api': api, '/files': api } },
});
