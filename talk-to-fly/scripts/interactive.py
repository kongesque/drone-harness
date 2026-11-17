"""Interactive, loopback-only natural-language missions using the reviewed agent."""
from datetime import datetime
import json
from pathlib import Path
import queue
import threading
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from agent_trace import AgentTrace, install_trace
from baseline import ROOT, evaluation_args, reset_simulated_battery, save_json
from clarification import relay_clarification, request_clarification
from talk_to_fly.eval import runner
from talk_to_fly.eval.llm_cache import LLMCache


def execute_task(drone, folder, index, task, history, trace):
    args = evaluation_args(folder, 'full', plan_review=True)
    args.clarification_handler = lambda question: request_clarification(folder, trace, question, timeout=120)
    originals = (runner._plan_with_cache, runner.review_dsl, runner.execute_dsl_stepwise)
    install_trace(runner, trace)
    try:
        result = runner._execute_agentic_episode(args=args, drone=drone, suite_name='interactive',
            ep=SimpleNamespace(id=f'mission_{index}', category='interactive', command=task),
            llm_cache=LLMCache(folder/'cache.jsonl'), conversation_history=history)
        mission = result['mission']
        success = not result.get('failure_stage')
        record = {'task':task, 'success':success, 'failure_stage':result.get('failure_stage'),
                  'dsl':result.get('dsl'), 'plans':result.get('generated_plans'),
                  'executed_steps':mission.execution_history,
                  'conversation_history':result.get('conversation_history', [])}
        save_json(folder/f'mission_{index:04d}.json', record)
        trace.emit('result', phase='completed' if success else 'failed',
            summary='Mission steps verified. Ready for your next command.' if success else f"Mission stopped: {result.get('failure_stage')}")
        return success, record['conversation_history']
    except Exception as exc:
        import os
        message = str(exc).replace(os.getenv('DEEPSEEK_API_KEY', '\0'), '[redacted]')
        trace.emit('error', phase='failed', summary=message)
        partial = getattr(args, 'partial_mission_run', {})
        mission = partial.get('mission')
        retained_history = partial.get('conversation_history') or history
        record = {'task':task, 'success':False, 'error':message,
                  'plans':partial.get('generated_plans', []),
                  'executed_steps':getattr(mission, 'execution_history', []),
                  'conversation_history':retained_history}
        encoded = json.dumps(record).replace(os.getenv('DEEPSEEK_API_KEY', '\0'), '[redacted]')
        save_json(folder/f'mission_{index:04d}.json', json.loads(encoded))
        return False, retained_history
    finally:
        runner._plan_with_cache, runner.review_dsl, runner.execute_dsl_stepwise = originals


def run_interactive(viewer, drone):
    if not drone.is_simulation or drone.vehicle.parameters.get('SIM_SPEEDUP') is None:
        raise RuntimeError('Interactive web control requires local SITL')
    folder=ROOT/'runtime/interactive-runs'/datetime.now(ZoneInfo('Asia/Taipei')).strftime('%Y%m%d_%H%M%S')
    folder.mkdir(parents=True)
    history=[]; index=0; done=threading.Event()
    with viewer.telemetry.lock:
        viewer.telemetry.state.update(interactive=True, agent=True, mission='Ready for your command')
    def publish():
        while not done.wait(.2):
            try:
                activity=json.loads((folder/'agent-live.json').read_text())
                if activity.get('episode_index') != index: activity=None
            except (OSError, ValueError):
                activity=None
            with viewer.telemetry.lock:
                viewer.telemetry.state['activity']=activity
                relay_clarification(folder,viewer,{'status':'running','current':{'index':index}})
    publisher=threading.Thread(target=publish,daemon=True);publisher.start()
    try:
        while True:
            try: task=viewer.commands.get(timeout=.5)
            except queue.Empty: continue
            if task=='stop': return
            index+=1
            trace=AgentTrace(folder,index)
            with viewer.telemetry.lock:
                viewer.telemetry.state.update(interactive_task=task['text'],interactive_index=index)
            if not drone.vehicle.armed:
                reset_simulated_battery(drone)
            success, history=execute_task(drone,folder,index,task['text'],history,trace)
            if not success and drone.vehicle.armed:
                drone.land()
            viewer.finish(success)
    finally:
        done.set();publisher.join(timeout=2)
        if drone.vehicle.armed:drone.land()
