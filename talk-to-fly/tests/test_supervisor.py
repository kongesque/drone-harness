"""Native crashes preserve failures and resume once the failed process exits."""
import csv
import json
from pathlib import Path
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from baseline import CSV_COLUMNS, record_simulator_exit, save_json
from baseline_service import restartable_checkpoint, supervise


class SupervisorTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.runtime = self.root / "runtime"
        self.folder = self.runtime / "baseline-runs/test"
        self.folder.mkdir(parents=True)
        self.config = {"ablation": "full", "profile": "full", "planner_review": True}
        self.report = {"status": "failed", "completed": 1, "total": 375, "passed": 1, "failed": 0,
                       "current": {"index": 2, "id": "second", "category": "simple"}}
        save_json(self.folder / "config.json", self.config)
        save_json(self.folder / "progress.json", self.report)

    def native_exit(self):
        save_json(self.runtime / "simulator-exit.json", {
            "time": time.time(), "exit_code": -4, "folder": str(self.folder)})

    def child(self, code, native=False):
        def wait():
            if native:
                self.native_exit()
            return code
        return SimpleNamespace(pid=123, wait=wait, poll=lambda: code)

    def test_native_crash_resumes_saved_review_setting_and_archives_evidence(self):
        with patch("baseline_service.subprocess.Popen", side_effect=[self.child(1, native=True), self.child(0)]) as popen:
            self.assertEqual(supervise(self.root, ["initial"]), 0)
        command = popen.call_args_list[1].args[0]
        self.assertIn("--resume", command)
        self.assertIn("--plan-review", command)
        self.assertIn("--no-browser", command)
        self.assertEqual(command[command.index("--mode") + 1], "full")
        self.assertEqual(len(list((self.folder / "automatic-restarts").iterdir())), 1)

    def test_restart_limit_stops_repeated_native_failure(self):
        with patch("baseline_service.subprocess.Popen", side_effect=lambda *args, **kwargs: self.child(1, native=True)) as popen:
            self.assertEqual(supervise(self.root, ["initial"], max_restarts=1), 1)
        self.assertEqual(popen.call_count, 2)
        state = json.loads((self.runtime / "service-state.json").read_text())
        self.assertTrue(state["restart_limit_reached"])

    def test_task_failure_without_native_exit_does_not_restart(self):
        with patch("baseline_service.subprocess.Popen", return_value=self.child(1)) as popen:
            self.assertEqual(supervise(self.root, ["initial"]), 1)
        self.assertEqual(popen.call_count, 1)

    def test_stale_exit_completed_and_cancelled_runs_cannot_restart(self):
        self.native_exit()
        self.assertIsNone(restartable_checkpoint(self.root, time.time() + 1))
        for status in ("completed", "cancelled"):
            save_json(self.folder / "progress.json", {**self.report, "status": status})
            self.assertIsNone(restartable_checkpoint(self.root, 0))

    def prepare_records(self, rows):
        (self.folder / "results.jsonl").write_text("".join(json.dumps(row) + "\n" for row in rows))
        with (self.folder / "results.csv").open("w", newline="") as stream:
            csv.writer(stream).writerow(CSV_COLUMNS)

    def test_crashed_trial_is_recorded_once_as_a_failure(self):
        self.prepare_records([{"overall_idx": 1, "episode_id": "first", "success": True}])
        record_simulator_exit(self.folder, self.report, -4)
        record_simulator_exit(self.folder, self.report, -4)
        rows = [json.loads(line) for line in (self.folder / "results.jsonl").read_text().splitlines()]
        self.assertEqual(len(rows), 2)
        self.assertFalse(rows[-1]["success"])
        self.assertEqual(rows[-1]["failure_stage"], "simulator_crash")
        self.assertEqual((self.report["completed"], self.report["passed"], self.report["failed"]), (2, 1, 1))

    def test_existing_worker_failure_is_retained_exactly(self):
        self.prepare_records([{"overall_idx": 1, "episode_id": "first", "success": True},
                              {"overall_idx": 2, "episode_id": "second", "success": False, "failure_stage": "planning"}])
        before = (self.folder / "results.jsonl").read_bytes()
        record_simulator_exit(self.folder, self.report, -4)
        self.assertEqual((self.folder / "results.jsonl").read_bytes(), before)
        self.assertEqual(self.report["last_result"]["stage"], "planning")
