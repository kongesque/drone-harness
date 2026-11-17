import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from interactive import execute_task, run_interactive
from agent_trace import AgentTrace
from talk_to_fly.eval import runner
from talk_to_fly.llm.controller import PlanReview

class InteractiveTests(unittest.TestCase):
    def test_reviewed_task_executes_records_steps_and_restores_trace_wrappers(self):
        with tempfile.TemporaryDirectory() as directory:
            folder=Path(directory);calls=[]
            drone=NS(skills=NS(get_skill=lambda name:NS(execute=lambda args:calls.append(name) or True) if name=='probe' else None),get_status_dict=lambda:{'armed':False})
            original=runner._plan_with_cache
            with patch.object(runner,'plan_dsl',return_value=('probe;',NS(ttft_ms=1,total_ms=2))),patch.object(runner,'review_dsl',return_value=PlanReview()):
                success,history=execute_task(drone,folder,1,'Run probe',[],AgentTrace(folder,1))
            self.assertTrue(success)
            self.assertEqual(calls,['probe'])
            self.assertIs(runner._plan_with_cache,original)
            record=json.loads((folder/'mission_0001.json').read_text())
            self.assertEqual(record['executed_steps'][0]['status'],'success')
            self.assertTrue(history)

    def test_physical_drone_is_rejected_before_interactive_loop(self):
        with self.assertRaisesRegex(RuntimeError,'local SITL'):
            run_interactive(None,NS(is_simulation=False))

    def test_provider_error_retains_executed_steps_and_prior_plan(self):
        with tempfile.TemporaryDirectory() as directory:
            folder=Path(directory)
            drone=NS(skills=NS(get_skill=lambda name:NS(execute=lambda args:False)),get_status_dict=lambda:{'armed':False})
            with patch.object(runner,'plan_dsl',side_effect=[('probe;',NS(ttft_ms=1,total_ms=2)),RuntimeError('connection lost')]),patch.object(runner,'review_dsl',return_value=PlanReview()):
                success,history=execute_task(drone,folder,1,'Run probe',[],AgentTrace(folder,1))
            self.assertFalse(success)
            record=json.loads((folder/'mission_0001.json').read_text())
            self.assertEqual(record['executed_steps'][0]['command'],'probe;')
            self.assertEqual(record['plans'][0]['draft_dsl'],'probe;')
