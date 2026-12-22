import json
import os
import sys
from types import SimpleNamespace

import pytest

from drone_harness.drone import SimTello, TelloDriver


# Windows' clock moves in 16 ms steps (Python 3.12), which at 200x speed is 3 simulated seconds: longer
# than a pad reading, and most of the way between keepalives. There the tests fly nearer to the 10x speed
# the evaluation uses. DRONE_HARNESS_SLOW_TESTS=1 does the same elsewhere.
SLOWER = 8 if sys.platform == "win32" or os.getenv("DRONE_HARNESS_SLOW_TESTS") else 1


def speed(time_scale: float) -> float:
    """The time scale for a test that wants `time_scale`, no faster than this computer's clock can follow."""
    return max(time_scale, min(time_scale * SLOWER, 0.1))


class FakeLLM:
    """OpenAI-compatible client stub returning scripted replies in order."""

    def __init__(self, *replies):
        self.replies = list(replies)
        self.requests = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))

    def create(self, **request):
        self.requests.append(request)
        reply = self.replies.pop(0)
        if isinstance(reply, dict):
            reply = json.dumps(reply)
        return SimpleNamespace(model=request["model"], usage=SimpleNamespace(prompt_tokens=10, completion_tokens=5),
                               choices=[SimpleNamespace(message=SimpleNamespace(content=reply))])


def ok_review(**extra):
    return {"requires_clarification": False, "clarification_question": "", "plan_issues": [],
            "safety_risks": [], "suggested_revision_needed": False, "revised_dsl": "",
            "summary": "Plan matches the request.", **extra}


@pytest.fixture
def sim_drone():
    driver = TelloDriver(SimTello(time_scale=speed(0.005), seed=2), kind="sim", keepalive_s=0.05)
    driver.connect()
    yield driver
