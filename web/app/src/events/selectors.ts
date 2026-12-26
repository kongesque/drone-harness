import type { LookState, MissionState, Phase, QuestionState, RunState, TaskState } from './reducer.ts'
import type { Metric, PreflightCheckId } from './types.ts'

/** Normalizes an angle into (-180, 180]. */
export function wrapDeg(degrees: number): number {
  const wrapped = ((((degrees + 180) % 360) + 360) % 360) - 180
  return wrapped === -180 ? 180 : wrapped
}

/** Runs in start order. */
export function selectRuns(state: MissionState): RunState[] {
  return state.runOrder.map((id) => state.runs[id]).filter((run): run is RunState => run !== undefined)
}

/** Tasks in display order, including replaced ones (shown struck through). */
export function selectTasks(run: RunState): TaskState[] {
  return run.taskOrder.map((id) => run.tasks[id])
}

/** The task currently running or verifying, if any. */
export function selectActiveTask(run: RunState): TaskState | undefined {
  const task = run.currentTaskId ? run.tasks[run.currentTaskId] : undefined
  return task && (task.status === 'running' || task.status === 'verifying') ? task : undefined
}

/**
 * Where the current task sits among the live tasks (replaced and skipped ones do not count),
 * for "Step 3 of 5". Null when no task is current.
 */
export function taskProgress(run: RunState): { index: number; total: number } | null {
  if (!run.currentTaskId) return null
  const live = run.taskOrder.filter((id) => {
    const status = run.tasks[id].status
    return status !== 'replaced' && status !== 'skipped'
  })
  const position = live.indexOf(run.currentTaskId)
  return position === -1 ? null : { index: position + 1, total: live.length }
}

export type LoopStep = 'observe' | 'verify' | 'diagnose' | 'correct'

/** Which step of Observe, Verify, Diagnose, Correct to highlight. Null when the loop is not active. */
export function loopStep(phase: Phase): LoopStep | null {
  switch (phase) {
    case 'executing':
      return 'observe'
    case 'verifying':
      return 'verify'
    case 'diagnosing':
      return 'diagnose'
    case 'correcting':
      return 'correct'
    default:
      return null
  }
}

export interface LiveObservation {
  metric: Metric
  observed: number
  target: number
  tolerance: number
  withinTolerance: boolean
}

/**
 * The live reading for a task, computed from the latest telemetry sample. For yaw this is the
 * signed change since the task started. Null when the task is not verifiable or there is no telemetry.
 */
export function liveObservation(run: RunState, task: TaskState): LiveObservation | null {
  const expected = task.expected
  const latest = run.telemetry.at(-1)
  // A pad-measured distance has no live reading: telemetry's position is dead-reckoned.
  if (!expected || !latest || expected.metric === 'distance_cm') return null

  const observed =
    expected.metric === 'altitude_cm'
      ? latest.altitudeCm
      : wrapDeg(latest.yawDeg - (expected.baseline ?? 0))

  return {
    metric: expected.metric,
    observed,
    target: expected.target,
    tolerance: expected.tolerance,
    withinTolerance: Math.abs(expected.target - observed) <= expected.tolerance,
  }
}

/** The pre-flight gate: every known check has passed. */
export const REQUIRED_PREFLIGHT_CHECKS: readonly PreflightCheckId[] = [
  'ui_pi_link',
  'pi_drone_link',
  'llm_reachable',
  'telemetry_fresh',
  'battery',
  'geofence',
  'stop_button',
  'area_clear',
]

export function isPreflightReady(state: MissionState): boolean {
  return REQUIRED_PREFLIGHT_CHECKS.every((check) => state.preflight[check]?.state === 'pass')
}

/** The question the run is waiting on, if any: what to ask, and the suggested answers. */
export function selectOpenQuestion(run: RunState): QuestionState | undefined {
  return run.phase === 'awaiting_reply' ? run.questions.at(-1) : undefined
}

/** Whether a picture was taken on the way to a thing (`near`), not in a search. */
export const onTheWay = (look: LookState) => look.of === 0

/**
 * The picture that settled a search: the last second look that saw the thing, unless that was something else, or in which
 * only the vision LLM saw it. On the way to a thing, the last one that saw it.
 */
export function foundLook(looks: LookState[] | undefined): LookState | undefined {
  return looks?.findLast((look) => (look.check || onTheWay(look)) && (look.seen ? look.verdict?.fits !== false : look.verdict?.fits))
}
