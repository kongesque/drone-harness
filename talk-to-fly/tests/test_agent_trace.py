"""Exercise actual upstream mission control with observed failed and replanned steps."""
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from agent_trace import AgentTrace, install_trace
from baseline import evaluation_args
from talk_to_fly.eval import runner


class AgentActivityTests(unittest.TestCase):
    def test_full_agent_replans_after_failed_step_and_trace_preserves_execution(self):
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary)
            trace = AgentTrace(folder, 1)
            calls = []

            def execute_skill(arguments):
                calls.append(arguments)
                return len(calls) > 1

            skill = SimpleNamespace(execute=execute_skill)
            drone = SimpleNamespace(skills=SimpleNamespace(get_skill=lambda name: skill if name == "probe" else None),
                                    get_status_dict=lambda: {"armed":False,"position":{"lat":1,"lon":2,"alt_agl":0}})
            args = evaluation_args(folder, "full")
            args.llm = "live"
            timings = SimpleNamespace(ttft_ms=1,total_ms=10)
            with patch.object(runner, "_plan_with_cache", runner._plan_with_cache), \
                 patch.object(runner, "review_dsl", runner.review_dsl), \
                 patch.object(runner, "execute_dsl_stepwise", runner.execute_dsl_stepwise), \
                 patch.object(runner, "plan_dsl", return_value=("probe();", timings)) as planner:
                install_trace(runner, trace)
                result = runner._execute_agentic_episode(args=args,drone=drone,suite_name="test",
                    ep=SimpleNamespace(id="test",category="simple",command="Complete the probe"),llm_cache=None,
                    conversation_history=[{"role":"user","content":"Previous task"}])
            self.assertEqual(result["failure_stage"], "")
            self.assertEqual(result["mission"].replan_count, 1)
            self.assertEqual(len(calls), 2)
            self.assertEqual(len(result["generated_plans"]), 2)
            self.assertTrue(planner.call_args_list[0].kwargs["current_status"])
            self.assertTrue(planner.call_args_list[1].kwargs["execution_history"])
            state = json.loads((folder/"agent-live.json").read_text())
            self.assertEqual(state["plan_source"], "replan_1")
            self.assertEqual(state["steps"][0]["status"], "passed")
            self.assertEqual(state["context"]["replans"], 1)
            events = [json.loads(line) for line in trace.journal.read_text().splitlines()]
            self.assertIn("replan", [event["kind"] for event in events])
            self.assertEqual([event["success"] for event in events if event["kind"]=="step_result"], [False,True])

    def test_generated_text_and_error_events_redact_credentials(self):
        with tempfile.TemporaryDirectory() as temporary, patch.dict("os.environ", {"DEEPSEEK_API_KEY":"fake-test-secret"}):
            trace = AgentTrace(temporary, 1)
            trace.plan_ready("l(fake-test-secret);")
            trace.emit("error",summary="Error: fake-test-secret")
            self.assertNotIn("fake-test-secret",trace.journal.read_text())
            self.assertNotIn("fake-test-secret",(Path(temporary)/"agent-live.json").read_text())

    def test_journal_keeps_events_beyond_bounded_live_snapshot(self):
        with tempfile.TemporaryDirectory() as temporary:
            trace = AgentTrace(temporary, 1)
            for index in range(45):
                trace.emit("check",summary=f"Check {index}")
            state = json.loads((Path(temporary)/"agent-live.json").read_text())
            self.assertEqual(len(state["events"]),40)
            self.assertEqual(len(trace.journal.read_text().splitlines()),46)
