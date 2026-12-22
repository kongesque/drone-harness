# Event fixtures

JSONL event logs (one event per line) that follow [docs/event-contract.md](../../docs/event-contract.md). The UI replays them with no backend, and the future Python backend can reuse them as test data.

| File | What it shows |
|---|---|
| `partial-rotation.llm-replan.jsonl` | The LLM strategy recovers from a rotation that stops at 58° of 90°. Two plan versions, one correction. |
| `partial-rotation.open-loop.jsonl` | Same plan and fault with no verification. The system reports success and ground truth says failed. |
| `limit-conflict.rule-based.jsonl` | A climb is rejected by the safety layer. The rule-based strategy has no rule for it, so it lands and reports. |
| `sim-square.rule-based.jsonl` | **Recorded** from the flight server's simulator: the square preset, flown and verified step by step, with real telemetry and ground truth. |
| `sim-recovery.llm-replan.jsonl` | **Recorded** the same way: a turn cut short twice on purpose. The rule corrects it once, then DeepSeek plans the remaining 15° and the rest of the mission. |

The first three are **generated scaffolding**, not recordings. Regenerate them with:

```bash
cd ../app && pnpm fixtures
```

The generator is [app/scripts/make-fixtures.ts](../app/scripts/make-fixtures.ts). It is type-checked against `app/src/events/types.ts`, so schema drift fails `pnpm typecheck`.

Recordings come from the flight server's simulator, so the UI's tests check what the server really sends. Record one with:

```bash
cd ../../server && .venv/bin/python scripts/record_fixture.py square ../web/fixtures/sim-square.rule-based.jsonl
```

The first argument is a preset (`hop`, `forward_back`, `square`) a `/dsl` plan, or `recovery`, which needs a model in `server/.env`.
