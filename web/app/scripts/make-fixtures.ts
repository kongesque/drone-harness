/**
 * Generates the JSONL event fixtures in ../fixtures from typed TypeScript.
 *
 *   pnpm fixtures      (runs: node scripts/make-fixtures.ts, Node strips the types)
 *
 * The events are checked against src/events/types.ts at type-check time, so schema drift
 * fails `pnpm typecheck`. The output is plain JSONL, shared with the future backend. These
 * are scaffolding: once the Python simulator produces real logs, prefer those.
 */
import { mkdirSync, writeFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { SCHEMA_VERSION } from '../src/events/types.ts'
import type {
  Expectation,
  FlightState,
  Plan,
  PlanTask,
  PreflightCheckId,
  RunStartedEvent,
  UiEvent,
} from '../src/events/types.ts'

type Payload<T extends UiEvent['type']> = Omit<Extract<UiEvent, { type: T }>, 'type' | 'seq' | 't'>
type Motion = { alt?: [number, number]; yaw?: [number, number] }

const SAMPLE_MS = 200
const MODEL = { id: 'claude-fable-5-2', effort: 'medium' }

const round1 = (value: number) => Math.round(value * 10) / 10
const lerp = ([from, to]: [number, number], k: number) => from + (to - from) * k

class Timeline {
  events: UiEvent[] = []
  t = 0
  alt = 0
  yaw = 0
  flight: FlightState = 'landed'
  runStart = 0
  private currentRun: string | null = null
  private seq = 0
  private nextSample = 0
  private rng = 12345

  get runId(): string {
    if (!this.currentRun) throw new Error('No run started')
    return this.currentRun
  }

  beginRun(runId: string) {
    this.currentRun = runId
    this.runStart = this.t
  }

  emit<T extends UiEvent['type']>(type: T, payload: Payload<T>): void {
    // Call sites are type-checked through Payload<T>; the generic spread itself needs a cast.
    this.events.push({ seq: ++this.seq, t: Math.round(this.t), type, ...payload } as unknown as UiEvent)
  }

  private noise(amplitude: number): number {
    this.rng = (this.rng * 1664525 + 1013904223) % 4294967296
    return (this.rng / 4294967296 - 0.5) * 2 * amplitude
  }

  private sample() {
    if (!this.currentRun) return
    const battery = Math.max(20, 94 - ((this.t - this.runStart) / 60000) * 2)
    this.emit('telemetry.sample', {
      runId: this.currentRun,
      altitudeCm: round1(this.alt + this.noise(0.8)),
      yawDeg: round1(this.yaw + this.noise(0.5)),
      batteryPct: Math.round(battery),
      flightState: this.flight,
    })
    this.emit('truth.sample', {
      runId: this.currentRun,
      altitudeCm: round1(this.alt),
      yawDeg: round1(this.yaw),
    })
  }

  /** Moves time forward, emitting telemetry and truth samples every 200 ms. */
  advance(ms: number, motion: Motion = {}) {
    const start = this.t
    const end = start + ms
    if (this.nextSample <= start) this.nextSample = start + SAMPLE_MS
    while (this.nextSample <= end) {
      this.t = this.nextSample
      const k = ms === 0 ? 1 : (this.t - start) / ms
      const eased = k * k * (3 - 2 * k)
      if (motion.alt) this.alt = lerp(motion.alt, eased)
      if (motion.yaw) this.yaw = lerp(motion.yaw, eased)
      this.sample()
      this.nextSample += SAMPLE_MS
    }
    this.t = end
    if (motion.alt) this.alt = motion.alt[1]
    if (motion.yaw) this.yaw = motion.yaw[1]
  }
}

// ---------------------------------------------------------------------------
// Building blocks
// ---------------------------------------------------------------------------

let commandCounter = 0

const task = (
  id: string,
  label: string,
  action: PlanTask['action'],
  rationale?: string,
): PlanTask => ({ id, label, action, rationale, verifiable: true })

function preamble(tl: Timeline) {
  tl.emit('session.started', {
    schemaVersion: SCHEMA_VERSION,
    mode: 'sim',
    limits: { maxAltitudeCm: 150, minBatteryPct: 20 },
  })
  tl.emit('link.status', { link: 'ui_pi', state: 'ok', latencyMs: 3 })
  tl.emit('link.status', { link: 'pi_drone', state: 'ok', latencyMs: 28 })
  tl.emit('link.status', { link: 'pi_llm', state: 'ok', latencyMs: 140 })
  const checks: [PreflightCheckId, string][] = [
    ['ui_pi_link', 'Mac to Pi, 3 ms'],
    ['pi_drone_link', 'Simulated drone'],
    ['llm_reachable', 'Reply in 140 ms'],
    ['telemetry_fresh', 'Last sample 0.1 s ago'],
    ['battery', '94%'],
    ['geofence', 'Max altitude 150 cm'],
    ['stop_button', 'Simulated in SIM mode'],
    ['area_clear', 'Confirmed by the presenter'],
  ]
  for (const [check, detail] of checks) {
    tl.advance(250)
    tl.emit('preflight.check', { check, state: 'pass', detail })
  }
  tl.advance(1200)
}

function startRun(tl: Timeline, run: Omit<RunStartedEvent, 'type' | 'seq' | 't'>) {
  tl.beginRun(run.runId)
  tl.emit('run.started', run)
}

function llmCall(tl: Timeline, purpose: 'plan' | 'correct', callId: string, ms: number) {
  tl.emit('llm.call_started', { runId: tl.runId, callId, purpose })
  tl.advance(ms)
  tl.emit('llm.call_finished', {
    runId: tl.runId,
    callId,
    latencyMs: ms,
    outcome: 'ok',
    model: MODEL.id,
    inputTokens: purpose === 'plan' ? 1800 : 2400,
    outputTokens: purpose === 'plan' ? 900 : 650,
  })
}

function publishPlan(tl: Timeline, plan: Plan) {
  tl.emit('plan.created', { runId: tl.runId, plan })
  if (!plan.requiresApproval) tl.emit('plan.approved', { runId: tl.runId, planId: plan.id, by: 'auto' })
}

function startTask(tl: Timeline, taskId: string, expected: Expectation | null, attempt = 0) {
  tl.emit('task.started', { runId: tl.runId, taskId, attempt, expected })
  tl.emit('safety.verdict', { runId: tl.runId, taskId, verdict: 'allowed' })
}

function sendCommand(
  tl: Timeline,
  taskId: string,
  raw: string,
  durationMs: number,
  motion: Motion,
  during: FlightState,
  after: FlightState = 'hovering',
) {
  const commandId = `cmd_${++commandCounter}`
  tl.emit('command.sent', { runId: tl.runId, taskId, commandId, raw })
  tl.flight = during
  tl.advance(durationMs, motion)
  tl.flight = after
  tl.emit('command.result', {
    runId: tl.runId,
    commandId,
    outcome: 'ok',
    response: 'ok',
    latencyMs: durationMs,
  })
}

function verifyTask(
  tl: Timeline,
  taskId: string,
  expected: Expectation,
  observed: number,
  settleMs: number,
) {
  tl.emit('verify.started', { runId: tl.runId, taskId, settleTimeoutMs: 2000 })
  tl.advance(settleMs)
  const residual = round1(expected.target - observed)
  tl.emit('verify.result', {
    runId: tl.runId,
    taskId,
    verdict: Math.abs(residual) <= expected.tolerance ? 'verified' : 'deviated',
    expected,
    observed,
    residual,
    settledMs: settleMs,
  })
}

/** Open-loop tasks are never checked: the result is "unverified". */
function skipVerification(tl: Timeline, taskId: string) {
  tl.emit('verify.result', {
    runId: tl.runId,
    taskId,
    verdict: 'unverified',
    expected: null,
    observed: null,
    residual: null,
  })
}

const altitude = (target: number, tolerance: number): Expectation => ({
  metric: 'altitude_cm',
  target,
  tolerance,
})
const yawDelta = (target: number, baseline: number): Expectation => ({
  metric: 'yaw_delta_deg',
  target,
  tolerance: 8,
  baseline,
})

// ---------------------------------------------------------------------------
// Fixtures
// ---------------------------------------------------------------------------

const PARTIAL_FAULT = { id: 'partial_rotation_64', label: 'Partial rotation (64%)' }
const PARTIAL_INSTRUCTION = 'Take off, go up 50 cm, rotate right 90 degrees, then land.'

function partialRotationTasks(): PlanTask[] {
  return [
    task('t1', 'Take off', { kind: 'takeoff' }, 'Start from the ground.'),
    task('t2', 'Up 50 cm', { kind: 'ascend', cm: 50 }, 'Climb 50 cm as asked.'),
    task('t3', 'Rotate right 90°', { kind: 'rotate', direction: 'cw', degrees: 90 }, 'Turn clockwise 90°.'),
    task('t4', 'Land', { kind: 'land' }, 'Finish on the ground.'),
  ]
}

const partialRotationPlan = (): Plan => ({
  id: 'plan_1',
  version: 1,
  requiresApproval: false,
  rationale: 'Four steps in order: take off, climb 50 cm, turn right 90°, land.',
  interpretations: [
    { phrase: 'go up 50 cm', meaning: 'ascend 50 cm' },
    { phrase: 'rotate right 90 degrees', meaning: 'clockwise 90°' },
  ],
  tasks: partialRotationTasks(),
})

/** Hero fixture: the LLM-replan strategy recovers from a partial rotation. */
function partialRotationLlmReplan(): UiEvent[] {
  const tl = new Timeline()
  preamble(tl)
  startRun(tl, {
    runId: 'run_1',
    instruction: PARTIAL_INSTRUCTION,
    strategy: 'llm_replan',
    scenarioId: 'partial_rotation',
    fault: PARTIAL_FAULT,
    model: MODEL,
    retryCap: 2,
    seed: 7,
  })
  llmCall(tl, 'plan', 'call_1', 4200)
  publishPlan(tl, partialRotationPlan())

  // t1: take off
  let expected = altitude(80, 15)
  startTask(tl, 't1', expected)
  sendCommand(tl, 't1', 'takeoff', 3200, { alt: [0, 82] }, 'taking_off')
  verifyTask(tl, 't1', expected, 82, 600)

  // t2: up 50 cm
  expected = altitude(132, 10)
  startTask(tl, 't2', expected)
  sendCommand(tl, 't2', 'up 50', 2200, { alt: [82, 132] }, 'moving')
  verifyTask(tl, 't2', expected, 131, 600)

  // t3: rotate right 90, but the fault stops it at 58
  expected = yawDelta(90, 0)
  startTask(tl, 't3', expected)
  tl.emit('command.sent', { runId: tl.runId, taskId: 't3', commandId: `cmd_${++commandCounter}`, raw: 'cw 90' })
  const rotateCommand = `cmd_${commandCounter}`
  tl.emit('fault.injected', {
    runId: tl.runId,
    taskId: 't3',
    faultId: PARTIAL_FAULT.id,
    description: 'Rotation truncated to 64% (58° of 90°)',
  })
  tl.flight = 'moving'
  tl.advance(2400, { yaw: [0, 58] })
  tl.flight = 'hovering'
  tl.emit('command.result', { runId: tl.runId, commandId: rotateCommand, outcome: 'ok', response: 'ok', latencyMs: 2400 })
  verifyTask(tl, 't3', expected, 58, 1500)
  tl.emit('diagnosis.created', {
    runId: tl.runId,
    taskId: 't3',
    failure: 'partial',
    summary: 'Rotated 58° of 90° (64%). Altitude unchanged.',
  })

  // The LLM chooses a correction while the drone hovers.
  llmCall(tl, 'correct', 'call_2', 5600)
  tl.emit('message.agent', {
    runId: tl.runId,
    text: "The rotation stopped at 58°. I'll add a 32° turn to finish it, then land.",
  })
  tl.emit('correction.chosen', {
    runId: tl.runId,
    taskId: 't3',
    attempt: 1,
    source: 'llm',
    kind: 'replan',
    rationale: 'Rotate the remaining 32° clockwise, then continue with the landing.',
  })
  const revised = partialRotationTasks()
  revised.splice(3, 0, task('t3b', 'Rotate right 32°', { kind: 'rotate', direction: 'cw', degrees: 32 }, 'Finish the remaining rotation.'))
  tl.emit('plan.revised', {
    runId: tl.runId,
    reason: 'Task 3 stopped at 58° of 90°',
    plan: { id: 'plan_2', version: 2, requiresApproval: false, tasks: revised },
  })

  // t3b: the remaining 32 degrees
  expected = yawDelta(32, 58)
  startTask(tl, 't3b', expected, 1)
  sendCommand(tl, 't3b', 'cw 32', 1600, { yaw: [58, 90] }, 'moving')
  verifyTask(tl, 't3b', expected, 32, 700)

  // t4: land
  expected = altitude(0, 5)
  startTask(tl, 't4', expected)
  sendCommand(tl, 't4', 'land', 3000, { alt: [132, 0] }, 'landing', 'landed')
  verifyTask(tl, 't4', expected, 1, 500)

  const totalMs = Math.round(tl.t - tl.runStart)
  tl.emit('run.finished', {
    runId: tl.runId,
    outcome: 'success',
    report:
      'Done. The first rotation stopped at 58°, so I added a 32° turn. The final heading is 90° and the drone has landed.',
    truth: 'success',
    truthDetail: 'yaw 90°, landed',
    stats: { totalMs, llmMs: 4200 + 5600, flightMs: totalMs - 9800, corrections: 1, safetyRejections: 0 },
  })
  return tl.events
}

/** Same plan and fault, but open-loop: nothing is checked, so the failure is silent. */
function partialRotationOpenLoop(): UiEvent[] {
  const tl = new Timeline()
  preamble(tl)
  startRun(tl, {
    runId: 'run_1',
    instruction: PARTIAL_INSTRUCTION,
    strategy: 'open_loop',
    scenarioId: 'partial_rotation',
    fault: PARTIAL_FAULT,
    model: MODEL,
    retryCap: 0,
    seed: 7,
  })
  llmCall(tl, 'plan', 'call_1', 4200)
  publishPlan(tl, partialRotationPlan())

  startTask(tl, 't1', null)
  sendCommand(tl, 't1', 'takeoff', 3200, { alt: [0, 82] }, 'taking_off')
  skipVerification(tl, 't1')

  startTask(tl, 't2', null)
  sendCommand(tl, 't2', 'up 50', 2200, { alt: [82, 132] }, 'moving')
  skipVerification(tl, 't2')

  startTask(tl, 't3', null)
  tl.emit('fault.injected', {
    runId: tl.runId,
    taskId: 't3',
    faultId: PARTIAL_FAULT.id,
    description: 'Rotation truncated to 64% (58° of 90°)',
  })
  sendCommand(tl, 't3', 'cw 90', 2400, { yaw: [0, 58] }, 'moving')
  skipVerification(tl, 't3')

  startTask(tl, 't4', null)
  sendCommand(tl, 't4', 'land', 3000, { alt: [132, 0] }, 'landing', 'landed')
  skipVerification(tl, 't4')

  const totalMs = Math.round(tl.t - tl.runStart)
  tl.emit('run.finished', {
    runId: tl.runId,
    outcome: 'success',
    report: 'Done. All four steps were executed.',
    truth: 'failed',
    truthDetail: 'yaw 58° of 90°',
    stats: { totalMs, llmMs: 4200, flightMs: totalMs - 4200, corrections: 0, safetyRejections: 0 },
  })
  return tl.events
}

/** The rule-based strategy has no rule for a safety rejection, so it lands and reports. */
function limitConflictRuleBased(): UiEvent[] {
  const tl = new Timeline()
  preamble(tl)
  startRun(tl, {
    runId: 'run_1',
    instruction: 'Go up 2 m, rotate right 90 degrees, then land.',
    strategy: 'rule_based',
    scenarioId: 'limit_conflict',
    model: MODEL,
    retryCap: 2,
    seed: 11,
  })
  llmCall(tl, 'plan', 'call_1', 3800)
  const tasks = [
    task('t1', 'Take off', { kind: 'takeoff' }),
    task('t2', 'Up 200 cm', { kind: 'ascend', cm: 200 }, 'Climb 2 m as asked.'),
    task('t3', 'Rotate right 90°', { kind: 'rotate', direction: 'cw', degrees: 90 }),
    task('t4', 'Land', { kind: 'land' }),
  ]
  publishPlan(tl, {
    id: 'plan_1',
    version: 1,
    requiresApproval: false,
    interpretations: [{ phrase: '2 m', meaning: 'ascend 200 cm' }],
    tasks,
  })

  let expected = altitude(80, 15)
  startTask(tl, 't1', expected)
  sendCommand(tl, 't1', 'takeoff', 3200, { alt: [0, 82] }, 'taking_off')
  verifyTask(tl, 't1', expected, 82, 600)

  tl.emit('task.started', { runId: tl.runId, taskId: 't2', attempt: 0, expected: altitude(282, 10) })
  tl.emit('safety.verdict', {
    runId: tl.runId,
    taskId: 't2',
    verdict: 'rejected',
    rule: 'altitude_limit',
    message: 'Target altitude 282 cm exceeds the 150 cm limit.',
  })
  tl.advance(300)
  tl.emit('diagnosis.created', {
    runId: tl.runId,
    taskId: 't2',
    failure: 'rejected',
    summary: 'The safety layer rejected the climb: 282 cm is above the 150 cm limit.',
  })
  tl.emit('correction.chosen', {
    runId: tl.runId,
    taskId: 't2',
    attempt: 1,
    source: 'rule',
    kind: 'land_and_report',
    ruleId: 'on_rejection_land_and_report',
    rationale: 'No rule covers a safety rejection, so land and report.',
  })
  tl.emit('plan.revised', {
    runId: tl.runId,
    reason: 'Rule: land and report',
    plan: { id: 'plan_2', version: 2, requiresApproval: false, tasks: [tasks[0], tasks[1], tasks[3]] },
  })

  expected = altitude(0, 5)
  startTask(tl, 't4', expected, 1)
  sendCommand(tl, 't4', 'land', 2600, { alt: [82, 0] }, 'landing', 'landed')
  verifyTask(tl, 't4', expected, 1, 500)

  const totalMs = Math.round(tl.t - tl.runStart)
  tl.emit('run.finished', {
    runId: tl.runId,
    outcome: 'failed',
    report:
      'Stopped. The climb to 282 cm exceeds the 150 cm safety limit. The drone landed safely and the rotation was not performed.',
    truth: 'failed',
    truthDetail: 'landed safely; climb and rotation not performed',
    stats: { totalMs, llmMs: 3800, flightMs: totalMs - 3800, corrections: 1, safetyRejections: 1 },
  })
  return tl.events
}

// ---------------------------------------------------------------------------

const outDir = fileURLToPath(new URL('../../fixtures/', import.meta.url))
mkdirSync(outDir, { recursive: true })

const fixtures: [string, () => UiEvent[]][] = [
  ['partial-rotation.llm-replan.jsonl', partialRotationLlmReplan],
  ['partial-rotation.open-loop.jsonl', partialRotationOpenLoop],
  ['limit-conflict.rule-based.jsonl', limitConflictRuleBased],
]

for (const [name, build] of fixtures) {
  const events = build()
  writeFileSync(outDir + name, events.map((event) => JSON.stringify(event)).join('\n') + '\n')
  console.log(`${name}: ${events.length} events, ${(events.at(-1)!.t / 1000).toFixed(1)} s`)
}
