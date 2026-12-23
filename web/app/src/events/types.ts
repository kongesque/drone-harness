/**
 * Event contract between the backend (Raspberry Pi) and the UI.
 *
 * The UI is a pure function of an ordered stream of these events. The backend owns all
 * mission state and all safety decisions; the UI only renders events and sends requests
 * (see ClientMessage). Human-readable catalog: docs/event-contract.md.
 *
 * Rules:
 * - Every event has `seq` (strictly increasing, 1-based, used for resume and de-duplication)
 *   and `t` (milliseconds since the session started, used for replay pacing).
 * - Run-scoped events carry `runId`. Session-scoped events do not.
 * - This file must stay import-free: scripts run it directly in Node (type stripping).
 * - Changes are additive where possible. Bump SCHEMA_VERSION on a breaking change.
 */

export const SCHEMA_VERSION = 1

// ---------------------------------------------------------------------------
// Vocabulary
// ---------------------------------------------------------------------------

export type Mode = 'sim' | 'real'

/** The four conditions from docs/design-decisions.md (7.5). */
export type Strategy = 'open_loop' | 'verify_abort' | 'rule_based' | 'llm_replan'

export type RunId = string
export type TaskId = string

export interface SafetyLimits {
  maxAltitudeCm: number
  minBatteryPct: number
  /** Furthest the drone may fly from its takeoff point. */
  maxRadiusCm?: number
  /** Plans with a flip are refused unless this is on. */
  allowFlips?: boolean
  /** The speed the drone moves at (the SDK `speed`), 10–100 cm/s. */
  speedCmS?: number
  /** In flight the drone lands at this battery or below. Always under `minBatteryPct`. */
  landBatteryPct?: number
  /** On the drone, each plan waits for `plan.approve`. Off, checked plans fly at once. */
  approvePlans?: boolean
  /** Horizontal moves are measured by mission pads, and corrected once, when a pad is in view at both ends. */
  missionPads?: boolean
  /** The gap between neighbouring mission pads, edge to edge, 10–280 cm. */
  padGapCm?: number
}

export type LinkId = 'ui_pi' | 'pi_drone' | 'pi_llm'
export type LinkState = 'ok' | 'degraded' | 'down'

export type PreflightCheckId =
  | 'ui_pi_link'
  | 'pi_drone_link'
  | 'llm_reachable'
  | 'telemetry_fresh'
  | 'battery'
  | 'geofence'
  | 'stop_button'
  | 'area_clear'
export type CheckState = 'pending' | 'pass' | 'fail'

/** 'killed' records that the backend sent the emergency stop command. */
export type SafetyState = 'normal' | 'holding' | 'landing' | 'killed'
export type StopSource = 'ui' | 'hardware' | 'agent' | 'supervisor'
export type SafetyRule =
  | 'altitude_limit'
  | 'battery_min'
  | 'rate_limit'
  | 'unsupported_action'
  | 'state_check'

export type FlightState = 'landed' | 'taking_off' | 'hovering' | 'moving' | 'landing'

export type HorizontalDirection = 'forward' | 'back' | 'left' | 'right'

/**
 * The supported action set (proposal section B), plus the rest of the flight server's DSL
 * (`go`, `return_home`, `face_takeoff`, `flip`, `say`). Horizontal moves (`move`, `go`,
 * `return_home`) cannot be verified from basic telemetry.
 */
export type ActionSpec =
  | { kind: 'takeoff'; heightCm?: number }
  | { kind: 'land' }
  | { kind: 'rotate'; direction: 'cw' | 'ccw'; degrees: number }
  | { kind: 'ascend'; cm: number }
  | { kind: 'descend'; cm: number }
  | { kind: 'move'; direction: HorizontalDirection; cm: number }
  | { kind: 'go'; forwardCm: number; rightCm: number; upCm: number }
  | { kind: 'return_home' }
  | { kind: 'face_takeoff' }
  | { kind: 'flip'; direction: HorizontalDirection }
  | { kind: 'say'; text: string }
  | { kind: 'hover'; seconds: number }
  | { kind: 'abort' }

export type Metric = 'altitude_cm' | 'yaw_delta_deg' | 'distance_cm'

/**
 * What the deterministic verifier expects after a task. Derived by code from the requested
 * action, never supplied by the LLM. For `yaw_delta_deg`, `target` is relative and `baseline`
 * is the absolute yaw at task start, so the UI can compute the live delta from telemetry.
 * `distance_cm` is a horizontal move measured by mission pads: `target` is the distance asked
 * and the observation how far it went that way. It arrives only with `verify.result`, since
 * telemetry has no measured position to show while the move flies.
 */
export interface Expectation {
  metric: Metric
  target: number
  tolerance: number
  baseline?: number
}

export interface PlanTask {
  /** Stable across plan versions: unchanged tasks keep their id, new tasks get a new one. */
  id: TaskId
  action: ActionSpec
  /** Short human label, for example "Rotate right 90°". */
  label: string
  rationale?: string
  /** False for actions the basic telemetry cannot confirm (forward/back). */
  verifiable: boolean
}

/** How the agent read an ambiguous phrase, shown as chips before flight. */
export interface Interpretation {
  phrase: string
  meaning: string
}

export interface Plan {
  /** Its own for each version: approving names the plan that was shown. */
  id: string
  /** 1 for the first plan; incremented by each revision. */
  version: number
  tasks: PlanTask[]
  interpretations?: Interpretation[]
  requiresApproval: boolean
  rationale?: string
  /** The flight-plan DSL the tasks were compiled from, when the backend has one. */
  dsl?: string
}

export type FailureType =
  | 'no_change'
  | 'partial'
  | 'overshoot'
  | 'wrong_direction'
  | 'delayed'
  | 'telemetry_stale'
  | 'rejected'
  | 'persistent'
  | 'unknown'

export type CorrectionKind =
  | 'resend'
  | 'residual'
  | 'replan'
  | 'skip_step'
  | 'land_and_report'
  | 'abort'

export type CorrectionSource = 'rule' | 'llm'

/** `success`/`failed` are what the system itself reports. `stopped` is a human stop. */
export type RunOutcome = 'success' | 'failed' | 'aborted' | 'stopped'

export type VerifyVerdict = 'verified' | 'deviated' | 'unverified' | 'stale'

export interface RunStats {
  totalMs: number
  llmMs: number
  flightMs: number
  corrections: number
  safetyRejections: number
}

// ---------------------------------------------------------------------------
// Events (server -> UI)
// ---------------------------------------------------------------------------

interface Base {
  seq: number
  t: number
}

// ---- Session scope

/** First event of a stream. A UI that receives it discards any previous state. */
/** `instant` answers at once; the others let the model reason first, for longer each step. */
export type ThinkingEffort = 'instant' | 'low' | 'high' | 'max'
/**
 * What an evaluation run flies. `plain`: a basic prompt, one try. `context`: the harness's planner, one try.
 * `harness`: also a check of the plan, correction and replanning.
 */
export type PlanSetting = 'plain' | 'context' | 'harness'

export interface SessionStartedEvent extends Base {
  type: 'session.started'
  schemaVersion: number
  mode: Mode
  limits: SafetyLimits
  /** Plans wait for `plan.approve` before they fly. */
  requiresApproval?: boolean
  /** Natural-language planning is available. Without it only explicit plans (`/dsl ...`) fly. */
  llm?: boolean
  /** The model that plans every run, set on the server. Absent without an LLM. */
  model?: { id: string }
  /** How much the model thinks, unless a request says otherwise. Absent without an LLM. */
  thinking?: ThinkingEffort
  /** True for a non-interactive baseline evaluation episode (shown on the Evaluation page, not as a chat mission). Absent otherwise. */
  benchmark?: boolean
}

export interface LinkStatusEvent extends Base {
  type: 'link.status'
  link: LinkId
  state: LinkState
  latencyMs?: number
}

export interface PreflightCheckEvent extends Base {
  type: 'preflight.check'
  check: PreflightCheckId
  state: CheckState
  detail?: string
}

export interface SafetyStateEvent extends Base {
  type: 'safety.state'
  state: SafetyState
  source: StopSource
  reason?: string
}

export interface SystemNoticeEvent extends Base {
  type: 'system.notice'
  level: 'info' | 'warn' | 'error'
  text: string
  code?: string
  runId?: RunId
}

/** The flight limits were changed in Settings; they apply from here on. */
export interface LimitsChangedEvent extends Base {
  type: 'limits.changed'
  limits: SafetyLimits
}

/**
 * The server named a saved mission (with the planner's LLM, from its first request), shortly
 * after the mission started. A live notice for the mission list: it is not part of saved logs.
 */
export interface ChatTitledEvent extends Base {
  type: 'chat.titled'
  chatId: string
  title: string
}

/**
 * A saved mission was made the current one again. The server then re-sends its runs (fresh run
 * ids, same chat id), so the runs of that chat before this marker are superseded by the copies
 * after it. A live notice; not part of saved logs.
 */
export interface ChatResumedEvent extends Base {
  type: 'chat.resumed'
  chatId: string
}

// ---- Run scope

export interface RunStartedEvent extends Base {
  type: 'run.started'
  runId: RunId
  instruction: string
  strategy: Strategy
  scenarioId?: string
  /** Set when a fault is being injected on purpose. The UI must label it. */
  fault?: { id: string; label: string }
  model?: { id: string; effort?: string }
  retryCap: number
  seed?: number
  /** The saved mission (chat) this run belongs to, when the backend saves missions. */
  chatId?: string
}

export interface LlmCallStartedEvent extends Base {
  type: 'llm.call_started'
  runId: RunId
  callId: string
  purpose: 'plan' | 'correct'
}

export interface LlmCallFinishedEvent extends Base {
  type: 'llm.call_finished'
  runId: RunId
  callId: string
  latencyMs: number
  outcome: 'ok' | 'refusal' | 'error'
  /** The model that actually answered (differs from the requested one after a fallback). */
  model?: string
  inputTokens?: number
  outputTokens?: number
}

export interface PlanCreatedEvent extends Base {
  type: 'plan.created'
  runId: RunId
  plan: Plan
}

export interface PlanRevisedEvent extends Base {
  type: 'plan.revised'
  runId: RunId
  plan: Plan
  reason: string
}

export interface PlanApprovedEvent extends Base {
  type: 'plan.approved'
  runId: RunId
  planId: string
  by: 'user' | 'auto'
}

export interface UserMessageEvent extends Base {
  type: 'message.user'
  runId?: RunId
  text: string
}

export interface AgentMessageEvent extends Base {
  type: 'message.agent'
  runId: RunId
  text: string
}

/**
 * The planner needs an answer before it can plan: the run waits. The answer is a `user.message`
 * (which arrives back as `message.user`); `question.skip` gives up instead. If nothing comes
 * within `timeoutS` the run ends without flying.
 */
export interface QuestionAskedEvent extends Base {
  type: 'question.asked'
  runId: RunId
  questionId: string
  text: string
  /** Short suggested answers, at most four. Empty when the planner had none to offer. */
  options: string[]
  timeoutS?: number
}

export interface TaskStartedEvent extends Base {
  type: 'task.started'
  runId: RunId
  taskId: TaskId
  /** 0 for tasks in the original plan; 1..retryCap for tasks created by a correction. */
  attempt: number
  /** Null when the task cannot be verified (open-loop, or move). */
  expected: Expectation | null
}

export interface SafetyVerdictEvent extends Base {
  type: 'safety.verdict'
  runId: RunId
  taskId: TaskId
  /** The safety layer rejects unsafe commands; it never silently clamps them. */
  verdict: 'allowed' | 'rejected'
  rule?: SafetyRule
  message?: string
}

export interface CommandSentEvent extends Base {
  type: 'command.sent'
  runId: RunId
  taskId: TaskId
  commandId: string
  /** The raw drone command, for example "cw 90". Shown in the developer drawer. */
  raw: string
}

export interface CommandResultEvent extends Base {
  type: 'command.result'
  runId: RunId
  commandId: string
  outcome: 'ok' | 'error' | 'timeout'
  response?: string
  latencyMs?: number
}

export interface FaultInjectedEvent extends Base {
  type: 'fault.injected'
  runId: RunId
  taskId?: TaskId
  faultId: string
  description: string
}

/** What the agent sees. May be delayed or noisy on purpose in a fault scenario. */
export interface TelemetrySampleEvent extends Base {
  type: 'telemetry.sample'
  runId: RunId
  altitudeCm: number
  yawDeg: number
  batteryPct: number
  flightState: FlightState
  /**
   * Horizontal position from the takeoff point, in the takeoff heading's frame. The TT has no
   * GPS, so this is the backend's dead-reckoned estimate from completed moves.
   */
  forwardCm?: number
  rightCm?: number
  rollDeg?: number
  pitchDeg?: number
  /**
   * With mission pads on: the pad under the drone (1 to 8), or null when none is seen. Left out when
   * there is no reading, as while the drone stands on the floor: it is too low to see a pad there.
   */
  missionPad?: number | null
}

/** Simulator ground truth. Never sent in REAL mode. */
export interface TruthSampleEvent extends Base {
  type: 'truth.sample'
  runId: RunId
  altitudeCm: number
  yawDeg: number
  /** Actual position in the simulator's fixed world frame: X forward, Y right, in cm. */
  xCm?: number
  yCm?: number
  /** Clockwise heading in the fixed world frame, independent of each takeoff's yaw reference. */
  headingDeg?: number
  flying?: boolean
  pitchDeg?: number
  rollDeg?: number
}

export interface VerifyStartedEvent extends Base {
  type: 'verify.started'
  runId: RunId
  taskId: TaskId
  settleTimeoutMs: number
}

export interface VerifyResultEvent extends Base {
  type: 'verify.result'
  runId: RunId
  taskId: TaskId
  verdict: VerifyVerdict
  expected: Expectation | null
  observed: number | null
  /** target - observed, signed. Null when there is nothing to compare. */
  residual: number | null
  settledMs?: number
}

export interface DiagnosisCreatedEvent extends Base {
  type: 'diagnosis.created'
  runId: RunId
  taskId: TaskId
  failure: FailureType
  summary: string
}

/** The decision record. Any resulting task changes arrive as a following plan.revised. */
export interface CorrectionChosenEvent extends Base {
  type: 'correction.chosen'
  runId: RunId
  taskId: TaskId
  /** 1-based: the LLM's corrections in this run (up to `retryCap`), or the rules' so far. */
  attempt: number
  source: CorrectionSource
  kind: CorrectionKind
  rationale?: string
  /** Identifies the rule when source is "rule". */
  ruleId?: string
}

export interface RunFinishedEvent extends Base {
  type: 'run.finished'
  runId: RunId
  outcome: RunOutcome
  /** What the system tells the user. */
  report: string
  /** Simulator ground-truth judgment of the goal. Null in REAL mode. */
  truth: 'success' | 'failed' | null
  truthDetail?: string
  stats: RunStats
}

export type UiEvent =
  | SessionStartedEvent
  | LinkStatusEvent
  | PreflightCheckEvent
  | SafetyStateEvent
  | SystemNoticeEvent
  | LimitsChangedEvent
  | ChatTitledEvent
  | ChatResumedEvent
  | RunStartedEvent
  | LlmCallStartedEvent
  | LlmCallFinishedEvent
  | PlanCreatedEvent
  | PlanRevisedEvent
  | PlanApprovedEvent
  | UserMessageEvent
  | AgentMessageEvent
  | QuestionAskedEvent
  | TaskStartedEvent
  | SafetyVerdictEvent
  | CommandSentEvent
  | CommandResultEvent
  | FaultInjectedEvent
  | TelemetrySampleEvent
  | TruthSampleEvent
  | VerifyStartedEvent
  | VerifyResultEvent
  | DiagnosisCreatedEvent
  | CorrectionChosenEvent
  | RunFinishedEvent

export type UiEventType = UiEvent['type']

// ---------------------------------------------------------------------------
// Requests (UI -> server). The UI asks; the backend decides.
// ---------------------------------------------------------------------------

export type ClientMessage =
  | {
      type: 'run.start'
      instruction: string
      strategy: Strategy
      scenarioId?: string
      faultId?: string
      model?: { id: string; effort?: string }
      /** Where to fly: the simulator or the real drone. The backend decides whether it can. */
      mode?: Mode
      /** How much the model thinks before it answers. Left out, the server's setting applies. */
      thinking?: ThinkingEffort
    }
  | { type: 'plan.approve'; runId: RunId; planId: string }
  /** Turn down a plan waiting for approval: the run ends and nothing flies. */
  | { type: 'plan.reject'; runId: RunId; planId: string }
  | { type: 'user.message'; runId?: RunId; text: string; model?: { id: string }; thinking?: ThinkingEffort }
  /** Give up on the open question: the run ends and nothing flies. */
  | { type: 'question.skip'; runId: RunId }
  | { type: 'safety.stop'; action: 'hold' | 'land' | 'kill' }
  | { type: 'safety.release' }
  /** Fly the simulator or the real drone from now on. An accepted switch starts a new session. */
  | { type: 'drone.switch'; mode: Mode }
  /** Start the simulator over: a new session with a full battery. Declined on the real drone. */
  | { type: 'drone.reset' }
  /** Change one or more flight limits. The backend holds them to its ranges. */
  | ({ type: 'limits.set' } & Partial<SafetyLimits>)
  | { type: 'preflight.confirm'; check: 'area_clear' }
  | { type: 'stream.resume'; afterSeq: number }
  /** Start a new mission: later runs go into a new saved chat, and the planner forgets the old one. */
  | { type: 'chat.new' }
  /** Make a saved mission the current one again, so the next instruction continues it. */
  | { type: 'chat.resume'; chatId: string }
  | { type: 'chat.rename'; chatId: string; title: string }
  | { type: 'chat.delete'; chatId: string }
  | { type: 'chat.delete_all' }
  /**
   * On an evaluation server: start a run, quick (one scenario of each category) or full (every
   * scenario 3 times). Without `plan`, the server's own setting holds. Local models (`ollama/...`) run with thinking off.
   */
  | {
      type: 'benchmark.start'
      size: 'quick' | 'full'
      model?: { id: string }
      plan?: PlanSetting
      thinking?: ThinkingEffort
    }
  /** On an evaluation server: permanently delete a finished run. */
  | { type: 'benchmark.delete'; id: string }

/** The Tello SDK state packet fields, in the SDK's own units. */
export type DroneStateField =
  | 'pitch' | 'roll' | 'yaw' // degrees
  | 'vgx' | 'vgy' | 'vgz' // dm/s
  | 'templ' | 'temph' // lowest and highest board temperature, °C
  | 'tof' | 'h' // cm: distance below, and height above takeoff
  | 'bat' // percent
  | 'baro' // m
  | 'time' // motor running time, s
  | 'agx' | 'agy' | 'agz' // cm/s²

/** `GET /api/ui/drone`: the connected drone's latest state packet. Asked for, not a logged event. */
export interface DroneReading {
  source: 'sim' | 'tt'
  /** A packet arrived in the last 2 s. When false, `state` is empty. */
  fresh: boolean
  state: Partial<Record<DroneStateField, number>>
}
