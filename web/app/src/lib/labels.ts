import type {
  ActionSpec,
  CorrectionKind,
  FailureType,
  Metric,
  RunOutcome,
  SafetyRule,
  TaskStatus,
} from '@/events'

/** Display text for the event vocabulary. Kept in one place so wording stays consistent. */

export const TASK_STATUS_LABEL: Record<TaskStatus, string> = {
  pending: 'Pending',
  running: 'Running',
  verifying: 'Verifying',
  verified: 'Verified',
  unverified: 'Not verified',
  deviated: 'Deviated',
  blocked: 'Blocked by safety',
  replaced: 'Replaced',
  skipped: 'Skipped',
  stopped: 'Stopped',
}

/** How far off the thing in a picture is: "1.5 m". */
export const distanceOf = (look: { distanceCm?: number } | undefined) =>
  look?.distanceCm ? `${(look.distanceCm / 100).toFixed(1)} m` : undefined

/** "a backpack", "an umbrella", "scissors". */
export function aThing(name: string): string {
  if (name === 'skis' || name === 'scissors') return name
  return `${/^[aeiou]/.test(name) ? 'an' : 'a'} ${name}`
}

/** What a vision LLM saw, with an article if it takes one: "a red bottle on a desk", "two red bottles". */
export function inASentence(what: string): string {
  return /^(an?|the|one|two|three|four|some|several|many|skis|scissors)\b/i.test(what) ? what : aThing(what)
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
    case 'find':
      return `Turn round until the camera sees ${action.things.map(aThing).join(', or else ')}`
    case 'near':
      return `Fly up to it in short moves and stop about 1 m away${action.tallCm ? ` (it is ${action.tallCm} cm tall)` : ''}`
    case 'hover':
      return `Hover for ${action.seconds} s`
    case 'abort':
      return 'Abort the mission'
  }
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
  not_found: 'Not found',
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

export const OUTCOME_LABEL: Record<RunOutcome, string> = {
  success: 'Succeeded',
  failed: 'Failed',
  aborted: 'Aborted',
  stopped: 'Stopped',
}

/**
 * Every duration in the UI is written one way, with a space before the unit like the plan's own
 * "Hover 5 s": "820 ms", "4.2 s", "1 min 5 s", "2 min". It is "min" because "m" is metres here.
 * A trailing "0 s" is dropped, and seconds are rounded before they are split, so 119.6 s is
 * "2 min", never "1 min 60 s".
 */
export function formatMs(ms: number): string {
  if (ms < 1000) return `${Math.round(ms)} ms`
  const seconds = ms / 1000
  if (seconds < 60) return `${seconds.toFixed(1)} s`
  return formatElapsed(Math.round(seconds) * 1000)
}

/** A running clock, and the header's total: "54 s", "1 min 40 s", "2 min". Whole seconds, since it ticks. */
export function formatElapsed(ms: number): string {
  const total = Math.max(0, Math.floor(ms / 1000))
  const minutes = Math.floor(total / 60)
  const seconds = total % 60
  if (minutes === 0) return `${seconds} s`
  return seconds === 0 ? `${minutes} min` : `${minutes} min ${seconds} s`
}

/** "82 cm" or "58°", with a real minus sign. */
export function formatValue(metric: Metric, value: number): string {
  const rounded = Math.round(value)
  const text = `${rounded < 0 ? '−' : ''}${Math.abs(rounded)}`
  return metric === 'yaw_delta_deg' ? `${text}°` : `${text} cm`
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
