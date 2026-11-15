"""Check the baseline workload and that one-shot planning excludes runtime context."""
from collections import Counter
import csv
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from baseline import build_suite, evaluation_args, load_checkpoint, terminate
from baseline_service import service_command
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


class CheckpointTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.folder = Path(self.temporary.name)
        self.suite = build_suite()
        (self.folder / 'suite.json').write_text(json.dumps(self.suite))
        (self.folder / 'config.json').write_text(json.dumps({'ablation':'one_shot','model':'deepseek-flash','repetitions':5}))
        (self.folder / 'history.json').write_text(json.dumps({'visible_history':[], 'conversation_history':[], 'run_origin_latlon':[1,2]}))
        (self.folder / 'progress.json').write_text(json.dumps({'completed':0,'passed':0,'failed':0,'started_at':100,'elapsed_s':25}))
        self.result = {'overall_idx':1, 'episode_id':self.suite['episodes'][0]['id'], 'success':True,
                       'visible_history_after_execution':['completed first trial'],
                       'objective':{'objective_checked':True,'objective_met':False},
                       'metrics':{'ttft_ms':123}, 'failure_stage':''}
        (self.folder / 'results.jsonl').write_text(json.dumps(self.result)+'\n')

    def test_completed_records_override_stale_progress_and_history(self):
        suite, history, report = load_checkpoint(self.folder, 'deepseek-flash')
        self.assertEqual(report['completed'],1)
        self.assertEqual(report['passed'],1)
        self.assertEqual(report['resume_count'],1)
        self.assertEqual(report['elapsed_s'],25)
        self.assertEqual(history['visible_history'],['completed first trial'])
        self.assertEqual(history['run_origin_latlon'],[1,2])
        with (self.folder/'results.csv').open() as stream:
            rows=list(csv.DictReader(stream))
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]['ttft_ms'],'123')
        self.assertEqual(rows[0]['objective_checked'],'True')
        self.assertEqual(rows[0]['objective_met'],'False')

    def test_partial_last_record_is_preserved_and_not_repeated_as_completed(self):
        with (self.folder/'results.jsonl').open('a') as stream:
            stream.write('{"overall_idx":2,')
        _, _, report = load_checkpoint(self.folder,'deepseek-flash')
        self.assertEqual(report['completed'],1)
        backups=list(self.folder.glob('incomplete-result-*.txt'))
        self.assertEqual(len(backups),1)
        self.assertEqual(backups[0].read_text(),'{"overall_idx":2,')
        self.assertEqual(len((self.folder/'results.jsonl').read_text().splitlines()),1)

    def test_resume_rejects_model_changes_and_duplicate_records(self):
        with self.assertRaisesRegex(ValueError,'original'):
            load_checkpoint(self.folder,'different-model')
        with self.assertRaisesRegex(ValueError,'original'):
            load_checkpoint(self.folder,'deepseek-flash',mode='full')
        with (self.folder/'results.jsonl').open('a') as stream:
            stream.write(json.dumps(self.result)+'\n')
        with self.assertRaisesRegex(ValueError,'out-of-order'):
            load_checkpoint(self.folder,'deepseek-flash')

    def test_service_runs_fixed_baseline_program_with_resume(self):
        command=service_command(Path('/tmp/project with spaces'),resume=True,no_browser=True)
        self.assertEqual(command,[
            '/bin/zsh','/tmp/project with spaces/Run Simulation.command','--baseline','--resume','--no-browser'])
        self.assertNotIn('--foreground',command)

    def test_full_checkpoint_retains_its_architecture(self):
        config = json.loads((self.folder/'config.json').read_text())
        config['ablation'] = 'full'
        (self.folder/'config.json').write_text(json.dumps(config))
        _, _, report = load_checkpoint(self.folder,'deepseek-flash',mode='full')
        self.assertEqual(report['mode'],'full')
        args = evaluation_args(self.folder,report['mode'])
        self.assertEqual(args.max_replans,2)
        self.assertTrue(runner._planner_context_enabled(args))
        self.assertTrue(runner._replanning_enabled(args))
