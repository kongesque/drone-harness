# Drone Harness

Natural-language control for the DJI RoboMaster TT, with a Python flight server,
a simulator, and a React web UI.

## Development

Requires **Node.js 24**, **pnpm 10.28.2**, **uv**, and **zsh**.
Run each terminal from the project root.

### Start the backend

```bash
cd server
./scripts/start-sim.command
```

The first run installs Python 3.12 and backend dependencies. The simulator API
runs at `http://127.0.0.1:8766`.

### Start the web UI

In a second terminal:

```bash
cd web/app
pnpm install --frozen-lockfile
pnpm dev --host 127.0.0.1 --port 5173 --strictPort
```

Open [localhost:5173](http://127.0.0.1:5173). Try `/dsl tk(1);sq(1);ld;`.
For natural-language commands, open **Settings → Models**, choose a provider,
and enter its API key. Click **Test connection**, then **Save**.
The next mission uses the saved model immediately. Use the message box model
picker to switch between available models on the active provider (such as
DeepSeek **V4.1 Flash** and **V4 Pro**) and set thinking effort (**Instant**,
**Low**, **High**, or **Max**) for each request.

Without the backend, the UI replays recorded flights. Stop both servers with
**Ctrl+C** in each terminal.

## Documentation

- [Backend setup, flight DSL, and API](server/README.md)
- [Web UI development](web/app/README.md)
- [Event contract](docs/event-contract.md)
- [Design decisions](docs/design-decisions.md)
- [Hardware reference](docs/hardware-context.md)
