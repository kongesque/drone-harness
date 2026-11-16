"""Regression checks for recorded grading and flight-control failure modes."""
import math
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from baseline import build_suite, FOCUSED_IDS
from talk_to_fly.core.monitor import MissionMonitor
from talk_to_fly.eval import runner
from talk_to_fly.eval.objective import evaluate_mission_objective
from talk_to_fly.uav.mavlink_wrapper import MavlinkWrapper


def state(north=0, east=0, altitude=2):
    return {"position":{"lat":math.degrees(north/6378137),"lon":math.degrees(east/6378137),"alt_agl":altitude},
            "armed":True,"heading_degrees":0}


class ReliabilityTests(unittest.TestCase):
    def test_focused_workload_keeps_original_scenarios_and_oracles(self):
        full={ep['id']:ep for ep in build_suite('full')['episodes']}
        focused=build_suite('full','focused')['episodes']
        self.assertEqual({ep['id'] for ep in focused},FOCUSED_IDS)
        self.assertEqual(len(focused)*5,30)
        for episode in focused:
            self.assertEqual(episode,full[episode['id']])

    def test_grader_counts_completed_altitude_action_before_replan(self):
        mission=NS(execution_history=[{'command':'mu(1);'},{'command':'mf(2);'},{'command':'ld;'}])
        with tempfile.TemporaryDirectory() as directory:
            telemetry=Path(directory)/'telemetry.csv'
            telemetry.write_text('t_rel_s,lat,lon,alt_m,groundspeed_mps,heading_deg\n0,1,2,3,0,0\n1,1,2,4,0,0\n2,1,2,0,0,0\n')
            oracle={'type':'requirements','min_alt_m':3.5,'require_skills':['mu'],'forbid_skills':['tk']}
            wrong=evaluate_mission_objective(dsl='mf(2);ld;',telemetry_csv=telemetry,oracle=oracle)
            fixed=evaluate_mission_objective(dsl=runner._executed_dsl({'mission':mission}),telemetry_csv=telemetry,oracle=oracle)
            self.assertFalse(wrong['objective_met'])
            self.assertTrue(fixed['objective_met'])
            mission.execution_history.insert(0,{'command':'tk(3);'})
            forbidden=evaluate_mission_objective(dsl=runner._executed_dsl({'mission':mission}),telemetry_csv=telemetry,oracle=oracle)
            self.assertFalse(forbidden['objective_met'])

    def test_recorded_undershoot_is_rejected_and_overclimb_is_rejected(self):
        monitor=MissionMonitor()
        movement=monitor.evaluate(NS(name='mr',args_list=[2]),raw_result=True,before_state=state(),after_state=state(east=1.235,north=-.134))
        self.assertFalse(movement.success)
        climb=monitor.evaluate(NS(name='mu',args_list=[1]),raw_result=True,before_state=state(altitude=3),after_state=state(altitude=4.8))
        self.assertFalse(climb.success)
        drone=NS(descend=Mock(return_value=True),ascend=Mock(return_value=True))
        self.assertIsNotNone(monitor._recover_mu(drone,None,climb))
        drone.descend.assert_called_once()

    def test_vertical_only_target_requires_settling_instead_of_early_success(self):
        drone=object.__new__(MavlinkWrapper)
        drone._distance_to_target=Mock(return_value=(0,0,0))
        drone._settle_at_target=Mock(return_value=False)
        target=NS(lat=1,lon=2,alt=4)
        self.assertFalse(drone._goto_target_location(target))
        drone._settle_at_target.assert_called_once_with(target)

    def test_altitude_crossing_with_vertical_velocity_does_not_finish_hold(self):
        drone=object.__new__(MavlinkWrapper)
        drone.vehicle=NS(velocity=[0,0,-1])
        drone._issue_simple_goto=Mock(return_value=True)
        drone._distance_to_target=Mock(return_value=(0,0,0))
        drone._safe_get_alt=Mock(return_value=4)
        drone._safe_groundspeed=Mock(return_value=0)
        drone._send_ned_velocity=Mock()
        drone._stop_motion=Mock()
        with patch('talk_to_fly.uav.mavlink_wrapper.time.monotonic',side_effect=[0,.1,.2,2]),patch('talk_to_fly.uav.mavlink_wrapper.time.sleep'):
            self.assertFalse(drone._settle_at_target(NS(alt=4),timeout=1))
        drone._issue_simple_goto.assert_not_called()
        self.assertGreater(drone._send_ned_velocity.call_args.args[2],0)
