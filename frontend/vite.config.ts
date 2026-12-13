import { fileURLToPath, URL } from 'node:url'
import react from '@vitejs/plugin-react'
import { visualizer } from 'rollup-plugin-visualizer'
import { defineConfig } from 'vite'

// https://vite.dev/config/
export default defineConfig(({ mode }) => ({
  plugins: [
    react(),
    ...(mode === 'analyze'
      ? [visualizer({ filename: 'dist/stats.html', gzipSize: true, brotliSize: true })]
      : []),
  ],
  resolve: {
    alias: {
      '@': fileURLToPath(new URL('./src', import.meta.url)),
    },
  },
  server: {
    port: 5173,
    // The dev server (Dockerfile.dev / `npm run dev`) sits behind the public
    // hostname, and Vite rejects unknown Host headers with "Blocked request.
    // This host ... is not allowed" — which is exactly what the Railway
    // container used to answer. The production image has no dev server at all;
    // this list only keeps the dev workflow usable on a real hostname.
    allowedHosts: ['crm.sial-accountants.co.uk', '.up.railway.app'],
  },
  build: {
    // Chunking is left to Vite/Rolldown. The hand-written manualChunks groups
    // this project used to declare produced a circular chunk graph: the antd
    // chunk imported Rolldown's CommonJS helper from the app chunk, so the very
    // first statement threw "e is not a function" in production and the page
    // rendered blank. The automatic splitter keeps execution order correct and
    // already isolates antd per route (table, date-picker, form, tokens).
    chunkSizeWarningLimit: 1200,
  },
}))
