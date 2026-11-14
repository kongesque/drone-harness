# Event fixtures

JSONL event logs (one event per line) that follow [docs/event-contract.md](../../docs/event-contract.md). The UI replays them with no backend, and the future Python backend can reuse them as test data.

| File | What it shows |
|---|---|
| `partial-rotation.llm-replan.jsonl` | The LLM strategy recovers from a rotation that stops at 58° of 90°. Two plan versions, one correction. |
| `partial-rotation.open-loop.jsonl` | Same plan and fault with no verification. The system reports success and ground truth says failed. |
| `limit-conflict.rule-based.jsonl` | A climb is rejected by the safety layer. The rule-based strategy has no rule for it, so it lands and reports. |

These are **generated scaffolding**, not recordings. Regenerate them with:

```bash
cd ../app && pnpm fixtures
```

The generator is [app/scripts/make-fixtures.ts](../app/scripts/make-fixtures.ts). It is type-checked against `app/src/events/types.ts`, so schema drift fails `pnpm typecheck`. Once the Python simulator writes real logs, prefer those.
