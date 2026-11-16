import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from baseline import build_suite
from validation_pipeline import validate_focused


class ValidationGateTests(unittest.TestCase):
    def setUp(self):
        self.temporary=tempfile.TemporaryDirectory();self.addCleanup(self.temporary.cleanup)
        self.folder=Path(self.temporary.name)
        self.suite=build_suite('full','focused')
        (self.folder/'suite.json').write_text(json.dumps(self.suite))
        (self.folder/'config.json').write_text(json.dumps({'profile':'focused','planner_review':False,'ablation':'full','repetitions':5,'scenario_count':6,'sim_speedup':1}))
        self.progress={'status':'completed','total':30,'completed':30,'passed':30,'failed':0}
        (self.folder/'progress.json').write_text(json.dumps(self.progress))
        self.rows=[{'overall_idx':i+1,'episode_id':self.suite['episodes'][i%6]['id'],'success':True} for i in range(30)]
        self.save_rows()

    def save_rows(self):
        (self.folder/'results.jsonl').write_text(''.join(json.dumps(row)+'\n' for row in self.rows))

    def test_only_complete_passing_frozen_workload_opens_gate(self):
        self.assertEqual(validate_focused(self.folder)['profile'],'focused')
        self.rows[-1]['success']=False;self.save_rows()
        with self.assertRaisesRegex(ValueError,'records'):validate_focused(self.folder)

    def test_missing_trial_or_relaxed_oracle_keeps_gate_closed(self):
        self.rows.pop();self.save_rows()
        with self.assertRaises(ValueError):validate_focused(self.folder)
        self.suite['episodes'][0]['oracle']['min_path_m']=0
        (self.folder/'suite.json').write_text(json.dumps(self.suite))
        with self.assertRaisesRegex(ValueError,'frozen'):validate_focused(self.folder)
