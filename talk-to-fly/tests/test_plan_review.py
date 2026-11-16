import json
from pathlib import Path
import queue
import sys
import tempfile
import threading
import time
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from baseline import evaluation_args
from clarification import request_clarification, relay_clarification
from talk_to_fly.eval import runner
from talk_to_fly.llm.controller import PlanReview


class ReviewTests(unittest.TestCase):
    def run_mission(self, reviews, handler=None):
        calls=[]
        def skill(name):
            return NS(execute=lambda args:calls.append(name) or True) if name in ('probe','l') else None
        drone=NS(skills=NS(get_skill=skill),get_status_dict=lambda:{'armed':False})
        args=evaluation_args(Path('/tmp/test'),'full',plan_review=True)
        args.llm='live'
        if handler:args.clarification_handler=handler
        with patch.object(runner,'plan_dsl',return_value=('probe;',NS(ttft_ms=1,total_ms=2))), \
             patch.object(runner,'review_dsl',side_effect=reviews) as reviewer:
            result=runner._execute_agentic_episode(args=args,drone=drone,suite_name='test',
                ep=NS(id='test',category='simple',command='Run the probe'),llm_cache=None)
        return result,calls,reviewer

    def test_review_revision_runs_before_execution(self):
        result,calls,reviewer=self.run_mission([PlanReview(suggested_revision_needed=True,revised_dsl='2{probe;}',summary='Run twice.')])
        self.assertEqual(calls,['probe','probe'])
        self.assertEqual(result['generated_plans'][0]['review']['summary'],'Run twice.')
        self.assertEqual(result['generated_plans'][0]['draft_dsl'],'probe;')
        self.assertEqual(result['failure_stage'],'')

    def test_clarification_answer_returns_to_planning_without_automatic_guess(self):
        result,calls,reviewer=self.run_mission([PlanReview(requires_clarification=True,clarification_question='How many probes?'),PlanReview()],handler=lambda q:'One probe.')
        self.assertEqual(calls,['l','probe'])
        self.assertEqual(result['failure_stage'],'')
        self.assertEqual(result['generated_plans'][1]['source'],'clarification_1')
        self.assertIn('One probe.',result['generated_plans'][1]['request'])

    def test_unanswered_clarification_does_not_execute_the_flight_plan(self):
        result,calls,_=self.run_mission([PlanReview(requires_clarification=True,clarification_question='Which altitude?')],handler=lambda q:None)
        self.assertEqual(calls,['l'])
        self.assertEqual(result['failure_stage'],'clarification')

    def test_web_answer_relay_matches_request_and_records_operator_reply(self):
        with tempfile.TemporaryDirectory() as directory:
            folder=Path(directory);result=[]
            trace=NS(state={'episode_index':1},emit=lambda *args,**kwargs:None)
            thread=threading.Thread(target=lambda:result.append(request_clarification(folder,trace,'Altitude?',timeout=3)))
            thread.start()
            deadline=time.monotonic()+1
            while not (folder/'clarification-request.json').exists() and time.monotonic()<deadline:time.sleep(.01)
            request=json.loads((folder/'clarification-request.json').read_text())
            viewer=NS(answers=queue.Queue(),telemetry=NS(state={}))
            viewer.answers.put({'id':request['id'],'text':'3 meters'})
            relay_clarification(folder,viewer,{'status':'running','current':{'index':1}})
            thread.join(timeout=2)
            self.assertEqual(result,['3 meters'])
            self.assertFalse(json.loads((folder/'clarification-request.json').read_text())['pending'])

    def test_cancelled_episode_cannot_issue_the_next_skill(self):
        from talk_to_fly.dsl.dsl import execute_dsl_stepwise
        calls=[];cancel=threading.Event();cancel.set()
        drone=NS(skills=NS(get_skill=lambda name:NS(execute=lambda args:calls.append(name))))
        report=execute_dsl_stepwise('probe;',drone,cancel_event=cancel)
        self.assertFalse(report.success)
        self.assertEqual(calls,[])
