# Drone Harness web UI

The React application lives in [`app/`](app/), with shared replay logs in [`fixtures/`](fixtures/).

From this folder, start the dev server with:

```bash
cd app
pnpm install --frozen-lockfile
pnpm dev --host 127.0.0.1 --port 5173 --strictPort
```

Use Node 24 and pnpm 10.28.2, then open **http://127.0.0.1:5173**. Stop with **Ctrl+C**. If the flight server (`../server/`) is running on port 8766, the UI drives it live through the Vite proxy; otherwise it replays local fixtures and needs no backend or API keys.

See the [project README](../README.md) for the folder layout and commands, and the [app README](app/README.md) for implementation details. Project documentation is in [`../docs/`](../docs/); the original UI reference notes are in [`../docs/ui-reference/`](../docs/ui-reference/).
