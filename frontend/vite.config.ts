import react from '@vitejs/plugin-react'
import { defineConfig } from 'vitest/config'

// The SPA calls the API on its own origin (`/api/v1/...`). In development the
// dev server forwards those calls to the backend, so no CORS setup is needed.
const apiTarget = process.env.API_PROXY_TARGET ?? 'http://localhost:8000'

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: { '/api': { target: apiTarget, changeOrigin: true } },
  },
  test: {
    environment: 'jsdom',
    globals: true,
    setupFiles: ['./src/test/setup.ts'],
    css: false,
    restoreMocks: true,
    unstubGlobals: true,
  },
})
