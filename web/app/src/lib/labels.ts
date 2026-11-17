import type {
  ActionSpec,
  CorrectionKind,
  FailureType,
  Metric,
  RunOutcome,
  SafetyRule,
  Strategy,
  TaskStatus,
} from '@/events'

export const TASK_STATUS_LABEL: Record<TaskStatus, string> = {
  pending: 'pending',
  running: 'running',
  verifying: 'verifying',
  verified: 'verified',
  unverified: 'not verified',
  deviated: 'deviated',
  blocked: 'blocked by safety',
  replaced: 'replaced',
  skipped: 'skipped',
}

/** Plain-language description of an action, for the task details. */
export function describeAction(action: ActionSpec): string {
  switch (action.kind) {
    case 'takeoff':
      return action.heightCm === undefined ? 'Take off' : `Take off to ${action.heightCm} cm`
    case 'land':
      return 'Land'
    case 'rotate':
      return `Rotate ${action.direction === 'cw' ? 'clockwise' : 'counter-clockwise'} ${action.degrees}°`
    case 'ascend':
      return `Climb ${action.cm} cm`
    case 'descend':
      return `Descend ${action.cm} cm`
    case 'move':
      return `Move ${action.direction} ${action.cm} cm`
    case 'go': {
      const parts = (
        [
          ['forward', action.forwardCm],
          ['right', action.rightCm],
          ['up', action.upCm],
        ] as const
      )
        .filter(([, cm]) => cm !== 0)
        .map(([axis, cm]) => `${axis} ${cm} cm`)
      return `Fly straight: ${parts.join(', ')}`
    }
    case 'return_home':
      return 'Fly back to the takeoff point and land'
    case 'face_takeoff':
      return 'Turn to face the takeoff heading'
    case 'flip':
      return `Flip ${action.direction}`
    case 'say':
      return `Tell the operator: ${action.text}`
    case 'hover':
      return `Hover for ${action.seconds} s`
    case 'abort':
      return 'Abort the mission'
  }
}

/** Display text for the event vocabulary. Kept in one place so wording stays consistent. */

export const STRATEGY_LABEL: Record<Strategy, string> = {
  open_loop: 'Open-loop',
  verify_abort: 'Verify + abort',
  rule_based: 'Rule-based',
  llm_replan: 'LLM replan',
}

export const FAILURE_LABEL: Record<FailureType, string> = {
  no_change: 'No change',
  partial: 'Partial execution',
  overshoot: 'Overshoot',
  wrong_direction: 'Wrong direction',
  delayed: 'Delayed',
  telemetry_stale: 'Telemetry stale',
  rejected: 'Rejected by the safety layer',
  persistent: 'Persistent failure',
  unknown: 'Unknown failure',
}

export const CORRECTION_LABEL: Record<CorrectionKind, string> = {
  resend: 'Resend the command',
  residual: 'Correct the remainder',
  replan: 'Replan the remaining steps',
  skip_step: 'Skip the step',
  land_and_report: 'Land and report',
  abort: 'Abort the mission',
}

export const SAFETY_RULE_LABEL: Record<SafetyRule, string> = {
  altitude_limit: 'Altitude limit',
  battery_min: 'Battery minimum',
  rate_limit: 'Command rate limit',
  unsupported_action: 'Unsupported action',
  state_check: 'Flight state check',
}

/** Friendly names for scenario ids; unknown ids fall back to the instruction text. */
export const SCENARIO_LABEL: Record<string, string> = {
  normal: 'Normal flight',
  command_loss: 'Command loss',
  partial_rotation: 'Partial rotation',
  command_delay: 'Command delay',
  limit_conflict: 'Limit conflict',
  persistent_failure: 'Persistent failure',
  low_battery: 'Low battery',
  sim_square: 'Simulator square',
}

/**
 * A readable title for a recorded run, from its file name:
 * "partial-rotation.llm-replan" becomes "Partial rotation · LLM replan".
 */
export function fixtureTitle(name: string): string {
  const [scenario, strategy] = name.split('.')
  const scenarioLabel = scenario ? SCENARIO_LABEL[scenario.replaceAll('-', '_')] : undefined
  const strategyKey = strategy?.replaceAll('-', '_')
  const strategyLabel =
    strategyKey && strategyKey in STRATEGY_LABEL ? STRATEGY_LABEL[strategyKey as Strategy] : undefined
  if (!scenarioLabel) return name
  return strategyLabel ? `${scenarioLabel} · ${strategyLabel}` : scenarioLabel
}

export const OUTCOME_LABEL: Record<RunOutcome, string> = {
  success: 'Success',
  failed: 'Failed',
  aborted: 'Aborted',
  stopped: 'Stopped',
}

/** "820 ms", "4.2 s", "1 min 5 s". */
export function formatMs(ms: number): string {
  if (ms < 1000) return `${Math.round(ms)} ms`
  const seconds = ms / 1000
  if (seconds < 60) return `${seconds.toFixed(1)} s`
  const minutes = Math.floor(seconds / 60)
  return `${minutes} min ${Math.round(seconds - minutes * 60)} s`
}

/** A running clock for a wait in progress: "54s", "1m 40s". Whole seconds, since it ticks. */
export function formatElapsed(ms: number): string {
  const total = Math.max(0, Math.floor(ms / 1000))
  const minutes = Math.floor(total / 60)
  return minutes > 0 ? `${minutes}m ${total % 60}s` : `${total}s`
}

/** "82 cm" or "58°". */
export function formatValue(metric: Metric, value: number): string {
  const rounded = Math.round(value)
  return metric === 'altitude_cm' ? `${rounded} cm` : `${rounded}°`
}

/** Like formatValue but with an explicit sign, for residuals: "+32°". */
export function formatSigned(metric: Metric, value: number): string {
  const rounded = Math.round(value)
  const sign = rounded > 0 ? '+' : rounded < 0 ? '−' : ''
  return `${sign}${formatValue(metric, Math.abs(rounded))}`
}

/** "claude-fable-5-2 · medium". */
export function formatModel(model: { id: string; effort?: string } | undefined): string | null {
  if (!model) return null
  return model.effort ? `${model.id} · ${model.effort}` : model.id
}

/** Task ids look like "t3b". The user sees "3b". */
export function taskNumber(taskId: string): string {
  return taskId.replace(/^t/, '')
}
