import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { fileURLToPath, URL } from 'node:url'
import { defineConfig, type ProxyOptions } from 'vite'

/**
 * The flight server (server/, `python -m drone_harness`). It accepts requests only from its own
 * origin, so the proxy presents same-origin requests from this page as the server's own. A
 * request from any other page keeps its Origin, and the server refuses it.
 */
const FLIGHT_SERVER = process.env.FLIGHT_SERVER_URL ?? 'http://127.0.0.1:8766'

const flightServerProxy: ProxyOptions = {
  target: FLIGHT_SERVER,
  changeOrigin: true,
  configure: (proxy) => {
    proxy.on('proxyReq', (proxyReq, req) => {
      const origin = req.headers.origin
      if (origin && origin === `http://${req.headers.host}`) proxyReq.setHeader('origin', FLIGHT_SERVER)
    })
  },
}

// https://vite.dev/config/
export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: {
    alias: {
      '@': fileURLToPath(new URL('./src', import.meta.url)),
      // Shared JSONL event logs live outside app/ so the backend can use them too.
      '@fixtures': fileURLToPath(new URL('../fixtures', import.meta.url)),
    },
  },
  server: {
    // Allow the dev server to serve the shared fixtures folder one level up.
    fs: { allow: ['..'] },
    proxy: { '/api': flightServerProxy },
  },
  preview: {
    proxy: { '/api': flightServerProxy },
  },
})
