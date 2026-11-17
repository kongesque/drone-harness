"""Reproduce the reviewed run's quote parsing, state loss, and yaw failures."""
import json
import math
from pathlib import Path
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from baseline import build_suite, evaluation_args, REVIEWED_IDS, HostPauseGuard, HostSuspended
from talk_to_fly.core.monitor import MissionMonitor
from talk_to_fly.core.mission import Mission
from talk_to_fly.dsl.dsl import compile_dsl_steps
from talk_to_fly.eval import runner
from talk_to_fly.llm.controller import PlanReview
from talk_to_fly.skillset import create_low_level_skillset, create_high_level_skillset
from talk_to_fly.uav.mavlink_wrapper import MavlinkWrapper


class OfflineDrone:
    def __init__(self):
        self.skills = create_low_level_skillset(self)
        self.skills.skills.update(create_high_level_skillset(self.skills).skills)

    def __getattr__(self, name):
        return Mock(side_effect=AssertionError("No hardware calls during compilation"))


def state(heading, north=0, east=0):
    return {"armed": True, "heading_degrees": heading,
            "position": {"lat": math.degrees(north / 6378137),
                         "lon": math.degrees(east / 6378137), "alt_agl": 2}}


class ReviewedRegressions(unittest.TestCase):
    def test_reviewer_cannot_expand_explicit_remaining_sides(self):
        drone = OfflineDrone()
        task = "Complete only the remaining two sides of that square, then land."
        draft = "tk(2);mf(2);tcw(90);mf(2);ld;"
        candidate = "tk(2);4{mf(2);tcw(90);};ld;"
        mission = Mission.create(task)
        args = evaluation_args(Path('/tmp/review-test'), 'full', plan_review=True)
        args.llm = 'live'
        review = PlanReview(suggested_revision_needed=True, revised_dsl=candidate)
        with patch.object(runner, 'plan_dsl', return_value=(draft, NS(ttft_ms=1, total_ms=2))), \
             patch.object(runner, 'review_dsl', return_value=review) as reviewer:
            applied, _ = runner._plan_with_cache(args=args, llm_cache=None, suite_name='test',
                ep=NS(id='test', category='complex'), task_text=task, drone=drone,
                mission=mission, plan_source='initial')
        self.assertEqual(applied, draft)
        self.assertEqual(mission.last_candidate_dsl, candidate)
        self.assertIn('revision_rejected', mission.last_plan_review)
        self.assertEqual(mission.last_plan_review['motion_contract']['proposed_structure']['horizontal_segments'], 4)
        self.assertIn('"horizontal_segments": 2', reviewer.call_args.kwargs['mission_context'])

    def test_remaining_side_guard_accepts_a_valid_review_repair(self):
        drone = OfflineDrone()
        task = 'Fly the 2 remaining sides.'
        draft, candidate = '4{mf(2);tcw(90);};', '2{mf(2);tcw(90);};'
        review = {}
        applied = runner._constrain_reviewed_plan(task, draft, candidate, drone, Mission.create(task), review)
        self.assertEqual(applied, candidate)
        self.assertNotIn('revision_rejected', review)

    def test_remaining_side_guard_counts_successful_current_episode_steps_on_replan(self):
        drone = OfflineDrone()
        task = 'Finish the remaining two sides.'
        mission = Mission.create(task)
        mission.execution_history = [
            {'step_name': 'mf', 'args': [2], 'status': 'success'},
            {'step_name': 'mf', 'args': [0], 'status': 'success'},
            {'step_name': 'mf', 'args': [2], 'status': 'failure'},
            {'step_name': 'go', 'args': ['0,0,2'], 'status': 'success'}]
        review = {}
        self.assertEqual(runner._constrain_reviewed_plan(task, 'mf(2);', 'mf(2);', drone, mission, review), 'mf(2);')
        self.assertEqual(review['motion_contract']['completed_current_episode'], 1)

    def test_remaining_side_guard_stops_when_neither_plan_obeys_request(self):
        drone = OfflineDrone()
        task = 'Fly only the remaining two sides.'
        with self.assertRaises(runner.PlanConstraintError):
            runner._constrain_reviewed_plan(task, '4{mf(2);}', '3{mf(2);}', drone, Mission.create(task), {})
        question = 'l("Which remaining two sides?");'
        self.assertEqual(runner._constrain_reviewed_plan(task, '4{mf(2);}', question, drone, Mission.create(task), {}), question)

    def test_host_sleep_is_distinguished_from_normal_processing_delay(self):
        with patch('baseline.time.time', side_effect=[100, 110, 710]), \
             patch('baseline.time.monotonic', side_effect=[1, 11, 11.5]):
            guard = HostPauseGuard()
            guard.check()
            with self.assertRaisesRegex(HostSuspended, '599.5 s'):
                guard.check()

    def test_clarification_text_never_becomes_a_command(self):
        drone = OfflineDrone()
        for question in ('square (two sides already flown)?', 'remaining sides (mf(2);tcw(90);mf(2))?',
                         'current heading (297°)?', 'unbalanced text ) { and \\"quoted\\" heading (30)?'):
            code = 'l(' + json.dumps(question) + ');'
            with self.subTest(question=question):
                self.assertEqual(runner._validate_dsl_unknowns(drone, code), [])
                steps = compile_dsl_steps(code, drone)
                self.assertEqual([step.name for step in steps], ['l'])
                self.assertEqual(steps[0].args_list[0], question)

    def test_loop_logs_and_bare_unknown_commands_are_checked(self):
        drone = OfflineDrone()
        code = '2{l ("text } ) ; square(9)");mf(2);};ld;'
        self.assertEqual(runner._validate_dsl_unknowns(drone, code), [])
        self.assertEqual([s.name for s in compile_dsl_steps(code, drone)], ['l', 'mf', 'l', 'mf', 'ld'])
        self.assertEqual(runner._validate_dsl_unknowns(drone, code + 'square;'), ['square'])
        with self.assertRaisesRegex(ValueError, 'Unmatched parentheses'):
            compile_dsl_steps('l("unfinished);', drone)

    def test_connection_profile_preserves_both_original_scenarios(self):
        original = {e["id"]: e for e in build_suite("full")["episodes"]}
        selected = build_suite("full", "connection")["episodes"]
        self.assertEqual(len(selected) * 5, 10)
        self.assertEqual({e["id"] for e in selected}, {"complex_07_air_complete_partial_square", "complex_08_ground_prev_circle_opposite"})
        for episode in selected:
            self.assertEqual(episode, original[episode["id"]])

    def test_reviewed_profile_preserves_all_three_original_oracles(self):
        original = {e['id']: e for e in build_suite('full')['episodes']}
        selected = build_suite('full', 'reviewed')['episodes']
        self.assertEqual({e['id'] for e in selected}, REVIEWED_IDS)
        self.assertEqual(len(selected) * 5, 15)
        for episode in selected:
            self.assertEqual(episode, original[episode['id']])

    def test_partial_mission_survives_a_replan_provider_error(self):
        calls = []
        drone = NS(skills=NS(get_skill=lambda name: NS(execute=lambda args: calls.append(name) or False)),
                   get_status_dict=lambda: {'armed': False})
        args = evaluation_args(Path('/tmp/review-test'), 'full', plan_review=True)
        args.llm = 'live'
        with patch.object(runner, 'plan_dsl', side_effect=[('probe;', NS(ttft_ms=1, total_ms=2)), RuntimeError('provider disconnected')]), \
             patch.object(runner, 'review_dsl', return_value=PlanReview()):
            with self.assertRaisesRegex(RuntimeError, 'provider disconnected'):
                runner._execute_agentic_episode(args=args, drone=drone, suite_name='test',
                    ep=NS(id='test', category='simple', command='Run probe'), llm_cache=None)
        partial = args.partial_mission_run
        self.assertEqual(partial['generated_plans'][0]['draft_dsl'], 'probe;')
        self.assertEqual(partial['mission'].execution_history[0]['command'], 'probe;')
        self.assertEqual(calls, ['probe'])

    def test_held_yaw_is_sent_in_velocity_messages(self):
        drone = object.__new__(MavlinkWrapper)
        drone.vehicle = NS(message_factory=NS(set_position_target_local_ned_encode=Mock()),
                           send_mavlink=Mock(), flush=Mock())
        drone._held_heading_deg = 275
        drone._send_ned_velocity(1, 0, 0)
        values = drone.vehicle.message_factory.set_position_target_local_ned_encode.call_args.args
        self.assertEqual(values[4] & (1 << 10), 0)
        self.assertNotEqual(values[4] & (1 << 11), 0)
        self.assertAlmostEqual(values[14], math.radians(275))
        drone._held_heading_deg = None
        drone._send_ned_velocity(0, 0, 0)
        values = drone.vehicle.message_factory.set_position_target_local_ned_encode.call_args.args
        self.assertNotEqual(values[4] & (1 << 10), 0)

    def test_sideways_and_backward_moves_keep_body_orientation(self):
        drone = object.__new__(MavlinkWrapper)
        drone._held_heading_deg = None
        drone._acquire_busy = Mock(return_value=True)
        drone._release_busy = Mock()
        drone._safe_get_latlonalt = Mock(return_value=(0, 0, 2))
        drone._safe_get_heading = Mock(return_value=90)
        drone._record = Mock()
        drone.rotate = Mock(side_effect=AssertionError('Translation must not turn the body'))
        drone.turn_cw = drone.rotate
        drone.turn_ccw = drone.rotate
        def arrive(target, **kwargs):
            self.assertEqual(drone._held_heading_deg, 90)
            return True
        drone._goto_target_location = Mock(side_effect=arrive)
        for method, distance, expected_ne in ((drone.move_right, 2, (-2, 0)),
                                              (drone.move_left, 2, (2, 0)),
                                              (drone.move_backward, 3, (0, -3))):
            self.assertTrue(method(distance))
            target = drone._goto_target_location.call_args.args[0]
            self.assertAlmostEqual(math.radians(target.lat) * 6378137, expected_ne[0])
            self.assertAlmostEqual(math.radians(target.lon) * 6378137, expected_ne[1])
            self.assertIsNone(drone._held_heading_deg)

    def test_recorded_heading_drift_fails_position_and_hover_checks(self):
        monitor = MissionMonitor()
        hover = monitor.evaluate(NS(name='hv', args_list=[1]), raw_result=True,
            before_state=state(346), after_state=state(296))
        self.assertFalse(hover.success)
        self.assertEqual(hover.metrics['heading_hold_error_deg'], 50)
        movement = monitor.evaluate(NS(name='mf', args_list=[3]), raw_result=True,
            before_state=state(13), after_state=state(352, north=3*math.cos(math.radians(13)), east=3*math.sin(math.radians(13))))
        self.assertFalse(movement.success)
        self.assertAlmostEqual(movement.metrics['horizontal_residual_m'], 0)

    def test_hover_uses_heading_hold_without_waypoint_yaw_reset(self):
        drone = object.__new__(MavlinkWrapper)
        drone._held_heading_deg = None
        drone._acquire_busy = Mock(return_value=True)
        drone._release_busy = Mock()
        drone._safe_get_latlonalt = Mock(return_value=(1, 2, 3))
        drone._safe_get_heading = Mock(return_value=33)
        drone._target_feedback = Mock(return_value=(0, 0, 0, 0, 0))
        drone._settle_at_target = Mock(return_value=True)
        drone._record = Mock()
        drone.vehicle = NS(simple_goto=Mock())
        with patch('talk_to_fly.uav.mavlink_wrapper.time.monotonic', side_effect=[0, .1, .2, 2]), \
             patch('talk_to_fly.uav.mavlink_wrapper.time.sleep'):
            self.assertTrue(drone.hover(1))
        drone.vehicle.simple_goto.assert_not_called()
        self.assertIsNone(drone._held_heading_deg)
