"""Record a simulator flight as a contract event log (JSONL) for the React UI's replays.

    .venv/bin/python scripts/record_fixture.py square ../web/fixtures/sim-square.rule-based.jsonl
    .venv/bin/python scripts/record_fixture.py "/dsl tk(1);tcw(90);ld;" out.jsonl
    .venv/bin/python scripts/record_fixture.py recovery ../web/fixtures/sim-recovery.llm-replan.jsonl

The first argument is a preset name (hop, forward_back, square) or an instruction; without
an LLM key only presets and /dsl plans fly. The simulator runs in real time with a fixed
seed, so the replay keeps the real pacing. No network and no drone, except that `recovery`
(a turn cut short twice on purpose, then replanned) asks the model set in .env.
"""
from __future__ import annotations

import json
from pathlib import Path
import sys
import time

from drone_harness.api.bridge import ContractBridge
from drone_harness.drone import Fault, SimTello, TelloDriver
from drone_harness.drone.faults import TURNS
from drone_harness.mission import PRESETS, FlightSession

SETTLE_S = 1.0  # keep sampling after the run so the replay shows the drone at rest


def record(request: str, out: Path, *, timeout_s: float = 120.0) -> int:
    drone = TelloDriver(SimTello(seed=7), kind="sim")
    drone.connect()
    planner = None
    if request == "recovery":
        from dotenv import load_dotenv
        from drone_harness.planner import create_planner

        load_dotenv(Path(__file__).resolve().parents[1] / ".env")
        planner = create_planner()
        if planner is None:
            print("A recovery needs a model: set DEEPSEEK_API_KEY or an ollama/ model in .env", file=sys.stderr)
            return 1
        drone.tello.inject(Fault("short", TURNS, times=2))
    session = FlightSession(drone, planner=planner)
    bridge = ContractBridge(session)
    try:
        message = {"type": "run.start", "instruction": PRESETS[request][0], "scenarioId": request} \
            if request in PRESETS else {"type": "run.start", "instruction": request}
        if planner is not None:
            session.submit_plan("Take off to 1 m, turn right 90 degrees, fly forward 1 m and land.", "tk(1);tcw(90);mf(1);ld;")
            accepted, reason = True, None
        else:
            accepted, reason = bridge.handle({**message, "strategy": session.strategy})
        if not accepted:
            print(f"Not accepted: {reason}", file=sys.stderr)
            return 1
        deadline = time.monotonic() + timeout_s
        while not any(e["type"] == "run.finished" for e in bridge.events_after(0)):
            if time.monotonic() > deadline:
                print("The run did not finish in time", file=sys.stderr)
                return 1
            time.sleep(0.1)
        time.sleep(SETTLE_S)
        events = bridge.events_after(0)
    finally:
        session.close()
        bridge.close()
    out.write_text("".join(json.dumps(event, ensure_ascii=False) + "\n" for event in events), encoding="utf-8")
    print(f"Wrote {len(events)} events to {out}")
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 3:
        print(__doc__, file=sys.stderr)
        raise SystemExit(2)
    raise SystemExit(record(sys.argv[1], Path(sys.argv[2])))
