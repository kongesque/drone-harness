"""Check the baseline workload and that one-shot planning excludes runtime context."""
from collections import Counter
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from baseline import build_suite, terminate
from talk_to_fly.eval import runner


class BaselineTests(unittest.TestCase):
    def test_full_workload_preserves_75_distinct_upstream_scenarios(self):
        suite = build_suite()
        self.assertEqual(len(suite["episodes"]) * 5, 375)
        self.assertEqual(Counter(e["category"] for e in suite["episodes"]),
                         {"simple": 25, "compound": 25, "complex": 25})
        self.assertEqual(suite["episodes"][0]["timeout_s"], 75)
        self.assertEqual(suite["episodes"][25]["timeout_s"], 120)
        self.assertEqual(suite["episodes"][50]["timeout_s"], 210)
        self.assertIn("oracle", suite["episodes"][0])
        self.assertIn("visible_history", suite["episodes"][50])

    def test_one_shot_has_no_context_or_replanning(self):
        args = SimpleNamespace(ablation="one_shot", llm="live")
        with patch.object(runner, "plan_dsl", return_value=("tk(2);ld;", SimpleNamespace(ttft_ms=10, total_ms=100))) as planner:
            runner._plan_with_cache(args=args, llm_cache=None, suite_name="test", drone=None,
                ep=SimpleNamespace(id="test", category="simple"), task_text="Take off to 2m and land",
                mission=None, plan_source="initial", conversation_history=[{"role":"user", "content":"Hidden context"}])
        kwargs = planner.call_args.kwargs
        self.assertEqual(kwargs["execution_history"], [])
        self.assertEqual(kwargs["current_status"], {})
        self.assertEqual(kwargs["conversation_history"], [])
        self.assertIsNone(kwargs["mission_context"])
        self.assertFalse(runner._replanning_enabled(args))

    def test_deadline_worker_termination_stops_its_process(self):
        child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
        try:
            terminate(child)
            self.assertIsNotNone(child.poll())
        finally:
            if child.poll() is None:
                child.kill()
                child.wait()
