import type {
  ActionSpec,
  CheckState,
  CommandResultEvent,
  CorrectionKind,
  CorrectionSource,
  Expectation,
  FailureType,
  FindLookEvent,
  FindVerdictEvent,
  FlightState,
  Interpretation,
  LinkId,
  LinkState,
  Mode,
  Plan,
  PlanTask,
  PreflightCheckId,
  RunFinishedEvent,
  RunId,
  RunOutcome,
  RunStartedEvent,
  ThinkingEffort,
  SafetyLimits,
  SafetyRule,
  SafetyState,
  Strategy,
  StopSource,
  TaskId,
  UiEvent,
} from './types.ts'

/**
 * Pure reducer: (state, event) -> state. No React, no timers, no I/O.
 * State is updated immutably with structural sharing, so selector-based subscriptions
 * (for example Zustand) only re-render what actually changed.
 */

export const MAX_SERIES_POINTS = 1500
export const MAX_NOTICES = 50

// ---------------------------------------------------------------------------
// State
// ---------------------------------------------------------------------------

/** Derived from events, never sent. Maps onto the loop strip: Observe, Verify, Diagnose, Correct. */
export type Phase =
  | 'planning'
  | 'awaiting_reply'
  | 'awaiting_approval'
  | 'executing'
  | 'verifying'
  | 'diagnosing'
  | 'correcting'
  | 'finished'

export type TaskStatus =
  | 'pending'
  | 'running'
  | 'verifying'
  | 'verified'
  | 'unverified'
  | 'deviated'
  | 'blocked'
  | 'replaced'
  | 'skipped'
  | 'stopped'

export interface CommandRecord {
  id: string
  raw: string
  sentAt: number
  outcome?: CommandResultEvent['outcome']
  response?: string
  latencyMs?: number
}

/** One picture of a search (see FindLookEvent). */
export type LookState = Pick<
  FindLookEvent,
  'look' | 'of' | 'headingDeg' | 'check' | 'image' | 'seen' | 'seenAs' | 'confidence' | 'box' | 'distanceCm'
> & {
  /** On a second look: what the vision LLM said of the thing in it (see FindVerdictEvent). */
  verdict?: Pick<FindVerdictEvent, 'wanted' | 'fits' | 'what' | 'by'>
  /** On a look of the circle: what it saw turned out to be something else. */
  passedBy?: boolean
}

/** A look facing within this of a thing may be the one that first saw it: the camera sees about 55°. */
const IN_VIEW_DEG = 35

/** The looks once a verdict is in. It goes with the newest, and a "no" also marks the look that led there. */
function judged(looks: LookState[], { wanted, fits, what, by, headingDeg }: FindVerdictEvent): LookState[] {
  const away = (look: LookState) => Math.abs((((look.headingDeg - headingDeg) % 360) + 540) % 360 - 180)
  const led = fits === false && looks.findLast((look) => look.look !== null && look.seen && away(look) <= IN_VIEW_DEG)
  return looks.map((look, i) => {
    if (i === looks.length - 1) return { ...look, verdict: { wanted, fits, what, by } }
    return look === led ? { ...look, passedBy: true } : look
  })
}

export interface TaskState {
  id: TaskId
  action: ActionSpec
  label: string
  rationale?: string
  verifiable: boolean
  status: TaskStatus
  /** The plan version in which this task first appeared. */
  introducedIn: number
  attempt: number
  expected: Expectation | null
  observed: number | null
  residual: number | null
  startedAt?: number
  finishedAt?: number
  safety?: { verdict: 'allowed' | 'rejected'; rule?: SafetyRule; message?: string }
  commands: CommandRecord[]
  /** The pictures a `find` or `near` task took, in order. */
  looks?: LookState[]
  faults: string[]
  diagnosis?: { failure: FailureType; summary: string }
  correction?: {
    /** Log time when the correction was chosen. */
    at: number
    attempt: number
    source: CorrectionSource
    kind: CorrectionKind
    rationale?: string
    ruleId?: string
  }
}

/** One published version of the plan, with what changed since the previous one. */
export interface PlanRevision {
  version: number
  /** Why the plan changed. Absent for version 1. */
  reason?: string
  t: number
  /** Tasks that first appeared in this version, in plan order. */
  added: TaskId[]
  /** Tasks this version dropped (they become "replaced"). */
  removed: TaskId[]
}

export interface TelemetryPoint {
  t: number
  altitudeCm: number
  yawDeg: number
  /** Left out without a recent reading. */
  batteryPct?: number
  flightState: FlightState
  forwardCm?: number
  rightCm?: number
  rollDeg?: number
  pitchDeg?: number
  /** The mission pad in view, null for none, left out without a reading. */
  missionPad?: number | null
}

export interface TruthPoint {
  t: number
  altitudeCm: number
  yawDeg: number
  xCm?: number
  yCm?: number
  headingDeg?: number
  flying?: boolean
  pitchDeg?: number
  rollDeg?: number
}

/** Annotations for the flight-recorder chart. */
export interface Marker {
  t: number
  kind: 'command' | 'fault' | 'verify'
  taskId: TaskId
  label: string
  ok?: boolean
}

export interface RunNote {
  t: number
  from: 'agent' | 'user'
  text: string
  /** The task that was most recently started when the note arrived. */
  afterTaskId?: TaskId
}

/** A question the planner asked before it could plan, and the answer once there is one. */
export interface QuestionState {
  id: string
  text: string
  options: string[]
  askedAt: number
  /** Seconds the run waits for an answer before it gives up. */
  timeoutS?: number
  answer?: string
}

export interface FinishedInfo {
  t: number
  outcome: RunOutcome
  report: string
  truth: RunFinishedEvent['truth']
  truthDetail?: string
  stats: RunFinishedEvent['stats']
}

export interface RunState {
  id: RunId
  /** The saved mission (chat) the run belongs to, if the backend saves them. */
  chatId?: string
  /** The simulator's room it was flown in; none is the empty grid. */
  room?: string
  instruction: string
  strategy: Strategy
  scenarioId?: string
  fault?: { id: string; label: string }
  model?: { id: string; effort?: string }
  retryCap: number
  startedAt: number
  phase: Phase
  /** Set while an LLM call is in flight, for "replanning (6 s)" style status. */
  thinking: { callId: string; purpose: 'plan' | 'correct'; since: number } | null
  llmMs: number
  llmCalls: number
  plan: { id: string; version: number } | null
  revisions: PlanRevision[]
  interpretations: Interpretation[]
  planRationale?: string
  tasks: Record<TaskId, TaskState>
  /** Display order. Replaced tasks keep their old position so the UI can show them struck through. */
  taskOrder: TaskId[]
  currentTaskId: TaskId | null
  corrections: number
  safetyRejections: number
  notes: RunNote[]
  /** In the order asked. The last one is open while the phase is `awaiting_reply`. */
  questions: QuestionState[]
  telemetry: TelemetryPoint[]
  truth: TruthPoint[]
  markers: Marker[]
  finished: FinishedInfo | null
}

export interface MissionState {
  /** Highest seq applied. Events at or below it are ignored (safe for resume and replays). */
  lastSeq: number
  /** `t` of the last applied event. */
  now: number
  session: {
    schemaVersion: number
    mode: Mode
    limits: SafetyLimits
    requiresApproval?: boolean
    room?: string
    llm?: boolean
    model?: { id: string }
    thinking?: ThinkingEffort
  } | null
  /** Limits changed since the session started; read them with `currentLimits`. */
  limits: SafetyLimits | null
  links: Partial<Record<LinkId, { state: LinkState; latencyMs?: number }>>
  /** The drone's battery now, null when unknown. Undefined in a saved log, which has only its runs' samples. */
  battery?: number | null
  preflight: Partial<Record<PreflightCheckId, { state: CheckState; detail?: string }>>
  safety: { state: SafetyState; source?: StopSource; reason?: string; since: number }
  notices: { t: number; level: 'info' | 'warn' | 'error'; text: string; code?: string; runId?: RunId }[]
  runOrder: RunId[]
  runs: Record<RunId, RunState>
  /** Chat id → the index in runOrder where its runs were last re-sent (`chat.resumed`). */
  resumedAt: Record<string, number>
}

/** The flight limits in force: the last change, else what the session started with. */
export function currentLimits(mission: MissionState): SafetyLimits | undefined {
  return mission.limits ?? mission.session?.limits
}

export function createInitialState(): MissionState {
  return {
    lastSeq: 0,
    now: 0,
    session: null,
    limits: null,
    links: {},
    preflight: {},
    safety: { state: 'normal', since: 0 },
    notices: [],
    runOrder: [],
    runs: {},
    resumedAt: {},
  }
}

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

function appendCapped<T>(items: T[], item: T, max: number): T[] {
  if (items.length < max) return [...items, item]
  return [...items.slice(items.length - max + 1), item]
}

function newTask(task: PlanTask, version: number): TaskState {
  return {
    id: task.id,
    action: task.action,
    label: task.label,
    rationale: task.rationale,
    verifiable: task.verifiable,
    status: 'pending',
    introducedIn: version,
    attempt: 0,
    expected: null,
    observed: null,
    residual: null,
    commands: [],
    faults: [],
  }
}

/**
 * Merges a revised plan into the display order. Tasks missing from the new plan keep their
 * old position (they become "replaced"); new tasks slot in before the next surviving task.
 */
export function mergeTaskOrder(oldOrder: TaskId[], newIds: TaskId[]): TaskId[] {
  const inNew = new Set(newIds)
  const placed = new Set<TaskId>()
  const result: TaskId[] = []
  let next = 0

  const place = (id: TaskId) => {
    if (!placed.has(id)) {
      placed.add(id)
      result.push(id)
    }
  }

  for (const id of oldOrder) {
    if (!inNew.has(id)) {
      place(id)
      continue
    }
    if (placed.has(id)) continue
    while (next < newIds.length) {
      const candidate = newIds[next++]
      place(candidate)
      if (candidate === id) break
    }
  }
  while (next < newIds.length) place(newIds[next++])
  return result
}

function applyPlan(run: RunState, plan: Plan, t: number, reason?: string): RunState {
  const newIds = plan.tasks.map((task) => task.id)
  const keep = new Set(newIds)
  const added = newIds.filter((id) => !run.tasks[id])
  const removed: TaskId[] = []
  const tasks: Record<TaskId, TaskState> = { ...run.tasks }

  for (const planTask of plan.tasks) {
    const existing = tasks[planTask.id]
    tasks[planTask.id] = existing
      ? {
          ...existing,
          action: planTask.action,
          label: planTask.label,
          rationale: planTask.rationale,
          verifiable: planTask.verifiable,
        }
      : newTask(planTask, plan.version)
  }

  for (const id of run.taskOrder) {
    if (keep.has(id)) continue
    const old = tasks[id]
    if (old.status === 'pending' || old.status === 'blocked' || old.status === 'deviated') {
      tasks[id] = { ...old, status: 'replaced' }
      removed.push(id)
    }
  }

  return {
    ...run,
    plan: { id: plan.id, version: plan.version },
    revisions: [...run.revisions, { version: plan.version, reason, t, added, removed }],
    interpretations: plan.interpretations ?? run.interpretations,
    planRationale: plan.rationale ?? run.planRationale,
    tasks,
    taskOrder: mergeTaskOrder(run.taskOrder, newIds),
  }
}

function createRun(event: RunStartedEvent): RunState {
  return {
    id: event.runId,
    chatId: event.chatId,
    room: event.room,
    instruction: event.instruction,
    strategy: event.strategy,
    scenarioId: event.scenarioId,
    fault: event.fault,
    model: event.model,
    retryCap: event.retryCap,
    startedAt: event.t,
    phase: 'planning',
    thinking: null,
    llmMs: 0,
    llmCalls: 0,
    plan: null,
    revisions: [],
    interpretations: [],
    tasks: {},
    taskOrder: [],
    currentTaskId: null,
    corrections: 0,
    safetyRejections: 0,
    notes: [],
    questions: [],
    telemetry: [],
    truth: [],
    markers: [],
    finished: null,
  }
}

function patchRun(state: MissionState, runId: RunId, change: (run: RunState) => RunState): MissionState {
  const run = state.runs[runId]
  if (!run) return state
  const next = change(run)
  if (next === run) return state
  return { ...state, runs: { ...state.runs, [runId]: next } }
}

function patchTask(
  run: RunState,
  taskId: TaskId,
  change: (task: TaskState) => TaskState,
): RunState {
  const task = run.tasks[taskId]
  if (!task) return run
  return { ...run, tasks: { ...run.tasks, [taskId]: change(task) } }
}

// ---------------------------------------------------------------------------
// Reducer
// ---------------------------------------------------------------------------

export function reduce(state: MissionState, event: UiEvent): MissionState {
  if (event.type === 'session.started') {
    return {
      ...createInitialState(),
      lastSeq: event.seq,
      now: event.t,
      session: {
        schemaVersion: event.schemaVersion,
        mode: event.mode,
        limits: event.limits,
        requiresApproval: event.requiresApproval,
        room: event.room,
        llm: event.llm,
        model: event.model,
        thinking: event.thinking,
      },
    }
  }
  if (event.seq <= state.lastSeq) return state

  const advanced: MissionState = { ...state, lastSeq: event.seq, now: event.t }

  switch (event.type) {
    case 'link.status':
      return {
        ...advanced,
        links: { ...advanced.links, [event.link]: { state: event.state, latencyMs: event.latencyMs } },
      }

    case 'drone.battery':
      return { ...advanced, battery: event.batteryPct }

    case 'preflight.check':
      return {
        ...advanced,
        preflight: { ...advanced.preflight, [event.check]: { state: event.state, detail: event.detail } },
      }

    // For the mission list (see the live store), not the mission itself.
    case 'chat.titled':
      return advanced

    // The runs re-sent after this marker replace the chat's earlier copies (see visibleRunIds).
    case 'chat.resumed':
      return { ...advanced, resumedAt: { ...advanced.resumedAt, [event.chatId]: advanced.runOrder.length } }

    case 'limits.changed':
      return { ...advanced, limits: event.limits }

    case 'safety.state':
      return {
        ...advanced,
        safety: { state: event.state, source: event.source, reason: event.reason, since: event.t },
      }

    case 'system.notice':
      return {
        ...advanced,
        notices: appendCapped(
          advanced.notices,
          { t: event.t, level: event.level, text: event.text, code: event.code, runId: event.runId },
          MAX_NOTICES,
        ),
      }

    case 'run.started': {
      const run = createRun(event)
      return {
        ...advanced,
        runOrder: advanced.runOrder.includes(run.id) ? advanced.runOrder : [...advanced.runOrder, run.id],
        runs: { ...advanced.runs, [run.id]: run },
      }
    }

    case 'llm.call_started':
      return patchRun(advanced, event.runId, (run) => ({
        ...run,
        thinking: { callId: event.callId, purpose: event.purpose, since: event.t },
        phase: event.purpose === 'plan' ? 'planning' : 'correcting',
      }))

    case 'llm.call_finished':
      return patchRun(advanced, event.runId, (run) => ({
        ...run,
        thinking: run.thinking?.callId === event.callId ? null : run.thinking,
        llmMs: run.llmMs + event.latencyMs,
        llmCalls: run.llmCalls + 1,
      }))

    case 'plan.created':
      return patchRun(advanced, event.runId, (run) => ({
        ...applyPlan(run, event.plan, event.t),
        phase: event.plan.requiresApproval ? 'awaiting_approval' : 'executing',
      }))

    case 'plan.revised':
      return patchRun(advanced, event.runId, (run) => ({
        ...applyPlan(run, event.plan, event.t, event.reason),
        phase: event.plan.requiresApproval ? 'awaiting_approval' : 'executing',
      }))

    case 'plan.approved':
      return patchRun(advanced, event.runId, (run) =>
        run.phase === 'awaiting_approval' ? { ...run, phase: 'executing' } : run,
      )

    case 'message.user': {
      const runId = event.runId
      if (!runId) return advanced
      return patchRun(advanced, runId, (run) => {
        const note: RunNote = { t: event.t, from: 'user', text: event.text, afterTaskId: run.currentTaskId ?? undefined }
        // While a question is open, what the user says is its answer, and the planner goes on.
        if (run.phase === 'awaiting_reply') {
          const questions = run.questions.map((question, index) =>
            index === run.questions.length - 1 ? { ...question, answer: event.text } : question,
          )
          return { ...run, questions, phase: 'planning', notes: [...run.notes, note] }
        }
        return { ...run, notes: [...run.notes, note] }
      })
    }

    case 'question.asked':
      return patchRun(advanced, event.runId, (run) => ({
        ...run,
        phase: 'awaiting_reply',
        questions: [
          ...run.questions,
          {
            id: event.questionId,
            text: event.text,
            options: event.options,
            askedAt: event.t,
            timeoutS: event.timeoutS,
          },
        ],
      }))

    case 'message.agent':
      return patchRun(advanced, event.runId, (run) => ({
        ...run,
        notes: [
          ...run.notes,
          { t: event.t, from: 'agent', text: event.text, afterTaskId: run.currentTaskId ?? undefined },
        ],
      }))

    case 'task.started':
      return patchRun(advanced, event.runId, (run) => {
        if (!run.tasks[event.taskId]) return run
        return {
          ...patchTask(run, event.taskId, (task) => ({
            ...task,
            status: 'running',
            attempt: event.attempt,
            expected: event.expected,
            startedAt: event.t,
          })),
          currentTaskId: event.taskId,
          phase: 'executing',
        }
      })

    case 'safety.verdict':
      return patchRun(advanced, event.runId, (run) => {
        if (!run.tasks[event.taskId]) return run
        const rejected = event.verdict === 'rejected'
        const next = patchTask(run, event.taskId, (task) => ({
          ...task,
          status: rejected ? 'blocked' : task.status,
          finishedAt: rejected ? event.t : task.finishedAt,
          safety: { verdict: event.verdict, rule: event.rule, message: event.message },
        }))
        return rejected ? { ...next, safetyRejections: next.safetyRejections + 1 } : next
      })

    case 'command.sent':
      return patchRun(advanced, event.runId, (run) => {
        if (!run.tasks[event.taskId]) return run
        const next = patchTask(run, event.taskId, (task) => ({
          ...task,
          commands: [...task.commands, { id: event.commandId, raw: event.raw, sentAt: event.t }],
        }))
        return {
          ...next,
          phase: 'executing',
          markers: [...next.markers, { t: event.t, kind: 'command', taskId: event.taskId, label: event.raw }],
        }
      })

    case 'command.result':
      return patchRun(advanced, event.runId, (run) => {
        const owner = Object.values(run.tasks).find((task) =>
          task.commands.some((command) => command.id === event.commandId),
        )
        if (!owner) return run
        return patchTask(run, owner.id, (task) => ({
          ...task,
          commands: task.commands.map((command) =>
            command.id === event.commandId
              ? { ...command, outcome: event.outcome, response: event.response, latencyMs: event.latencyMs }
              : command,
          ),
        }))
      })

    case 'fault.injected':
      return patchRun(advanced, event.runId, (run) => {
        const taskId = event.taskId ?? run.currentTaskId ?? undefined
        const next =
          taskId && run.tasks[taskId]
            ? patchTask(run, taskId, (task) => ({ ...task, faults: [...task.faults, event.description] }))
            : run
        return {
          ...next,
          markers: [
            ...next.markers,
            { t: event.t, kind: 'fault', taskId: taskId ?? '', label: event.description },
          ],
        }
      })

    case 'telemetry.sample':
      return patchRun(advanced, event.runId, (run) => ({
        ...run,
        telemetry: appendCapped(
          run.telemetry,
          {
            t: event.t,
            altitudeCm: event.altitudeCm,
            yawDeg: event.yawDeg,
            batteryPct: event.batteryPct,
            flightState: event.flightState,
            forwardCm: event.forwardCm,
            rightCm: event.rightCm,
            rollDeg: event.rollDeg,
            pitchDeg: event.pitchDeg,
            missionPad: event.missionPad,
          },
          MAX_SERIES_POINTS,
        ),
      }))

    case 'truth.sample':
      return patchRun(advanced, event.runId, (run) => ({
        ...run,
        truth: appendCapped(
          run.truth,
          {
            t: event.t, altitudeCm: event.altitudeCm, yawDeg: event.yawDeg,
            xCm: event.xCm, yCm: event.yCm, headingDeg: event.headingDeg, flying: event.flying,
            pitchDeg: event.pitchDeg, rollDeg: event.rollDeg,
          },
          MAX_SERIES_POINTS,
        ),
      }))

    case 'find.look':
      return patchRun(advanced, event.runId, (run) =>
        patchTask(run, event.taskId, (task) => ({
          ...task,
          looks: [
            ...(task.looks ?? []),
            {
              look: event.look, of: event.of, headingDeg: event.headingDeg, check: event.check, image: event.image,
              seen: event.seen, seenAs: event.seenAs, confidence: event.confidence, box: event.box,
              distanceCm: event.distanceCm,
            },
          ],
        })),
      )

    case 'find.verdict':
      return patchRun(advanced, event.runId, (run) =>
        patchTask(run, event.taskId, (task) => (task.looks?.length ? { ...task, looks: judged(task.looks, event) } : task)),
      )

    case 'verify.started':
      return patchRun(advanced, event.runId, (run) => {
        if (!run.tasks[event.taskId]) return run
        return {
          ...patchTask(run, event.taskId, (task) => ({ ...task, status: 'verifying' })),
          phase: 'verifying',
        }
      })

    case 'verify.result':
      return patchRun(advanced, event.runId, (run) => {
        if (!run.tasks[event.taskId]) return run
        const status: TaskStatus =
          event.verdict === 'verified'
            ? 'verified'
            : event.verdict === 'unverified'
              ? 'unverified'
              : 'deviated'
        const next = patchTask(run, event.taskId, (task) => ({
          ...task,
          status,
          expected: event.expected ?? task.expected,
          observed: event.observed,
          residual: event.residual,
          finishedAt: event.t,
        }))
        return {
          ...next,
          phase: status === 'deviated' ? 'diagnosing' : 'executing',
          markers: [
            ...next.markers,
            {
              t: event.t,
              kind: 'verify',
              taskId: event.taskId,
              label: event.verdict,
              ok: event.verdict === 'verified',
            },
          ],
        }
      })

    case 'diagnosis.created':
      return patchRun(advanced, event.runId, (run) => {
        if (!run.tasks[event.taskId]) return run
        return {
          ...patchTask(run, event.taskId, (task) => ({
            ...task,
            diagnosis: { failure: event.failure, summary: event.summary },
          })),
          phase: 'diagnosing',
        }
      })

    case 'correction.chosen':
      return patchRun(advanced, event.runId, (run) => {
        if (!run.tasks[event.taskId]) return run
        return {
          ...patchTask(run, event.taskId, (task) => ({
            ...task,
            correction: {
              at: event.t,
              attempt: event.attempt,
              source: event.source,
              kind: event.kind,
              rationale: event.rationale,
              ruleId: event.ruleId,
            },
          })),
          corrections: run.corrections + 1,
          phase: 'correcting',
        }
      })

    case 'run.finished':
      return patchRun(advanced, event.runId, (run) => {
        const tasks: Record<TaskId, TaskState> = { ...run.tasks }
        for (const id of run.taskOrder) {
          const status = tasks[id].status
          // Pending tasks never ran. A task still in motion was interrupted (a stop, or an error
          // that ended the run before its check): it started but did not finish.
          if (status === 'pending') tasks[id] = { ...tasks[id], status: 'skipped' }
          else if (status === 'running' || status === 'verifying') {
            tasks[id] = { ...tasks[id], status: 'stopped', finishedAt: event.t }
          }
        }
        return {
          ...run,
          tasks,
          phase: 'finished',
          thinking: null,
          currentTaskId: null,
          finished: {
            t: event.t,
            outcome: event.outcome,
            report: event.report,
            truth: event.truth,
            truthDetail: event.truthDetail,
            stats: event.stats,
          },
        }
      })

    default: {
      const unreachable: never = event
      return unreachable
    }
  }
}

/** Applies a batch of events in order. Convenience for tests and fixture replay. */
export function reduceAll(events: readonly UiEvent[], from: MissionState = createInitialState()): MissionState {
  return events.reduce(reduce, from)
}
