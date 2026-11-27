import react from '@vitejs/plugin-react'
import process from 'node:process'
import { defineConfig } from 'vite'

const apiPort = Number(process.env.FERMAH_PREFLIGHT_API_PORT ?? '8765')
if (!Number.isInteger(apiPort) || apiPort < 1 || apiPort > 65535) {
  throw new Error('FERMAH_PREFLIGHT_API_PORT must be an integer between 1 and 65535')
}

export default defineConfig({
  plugins: [react()],
  build: {
    outDir: '../src/fermah_preflight/web',
    emptyOutDir: true,
  },
  server: {
    host: '127.0.0.1',
    port: 5173,
    strictPort: true,
    proxy: {
      '/api': {
        target: `http://127.0.0.1:${apiPort}`,
        changeOrigin: true,
      },
    },
  },
})
