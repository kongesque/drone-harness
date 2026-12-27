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

/** Vendored in the server (static/models/README.md); imported with `?url`, so builds copy it. */
const TELLO_MODELS = fileURLToPath(new URL('../../server/src/drone_harness/api/static/models', import.meta.url))

/** The simulator's room and the arithmetic of its light, which the server draws the drone's camera from. */
const ROOM = fileURLToPath(new URL('../../server/src/drone_harness/simroom', import.meta.url))

// https://vite.dev/config/
export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: {
    alias: {
      '@': fileURLToPath(new URL('./src', import.meta.url)),
      // Shared JSONL event logs live outside app/ so the backend can use them too.
      '@fixtures': fileURLToPath(new URL('../fixtures', import.meta.url)),
      // The preserved Tello model asset, imported directly from the source checkout.
      '@tello-model': TELLO_MODELS,
      '@simroom': ROOM,
    },
  },
  server: {
    // Allow the dev server to serve the shared fixtures folder one level up, the Tello model, and the room.
    fs: { allow: ['..', TELLO_MODELS, ROOM] },
    proxy: { '/api': flightServerProxy },
  },
  preview: {
    proxy: { '/api': flightServerProxy },
  },
})
