import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

// En desarrollo el SPA corre en :5173 y reenvía /api, /health y /metrics al backend (:8000).
// En producción FastAPI sirve el build de `dist/` desde el mismo origen (sin CORS).
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      '/api': { target: 'http://localhost:8000' },
      '/health': { target: 'http://localhost:8000' },
      '/metrics': { target: 'http://localhost:8000' },
    },
  },
  build: {
    outDir: 'dist',
    sourcemap: false,
  },
});
