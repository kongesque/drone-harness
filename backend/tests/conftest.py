import json
from types import SimpleNamespace

import pytest

from drone_harness.drone import SimTello, TelloDriver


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
    driver = TelloDriver(SimTello(time_scale=0.005, seed=2), kind="sim", keepalive_s=0.05)
    driver.connect()
    yield driver
