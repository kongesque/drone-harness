import { describe, expect, it } from 'vitest'
import { FIXTURE_NAMES, loadFixture } from '../sources/fixtures.ts'
import {
  MAX_SERIES_POINTS,
  createInitialState,
  mergeTaskOrder,
  reduce,
  reduceAll,
  type MissionState,
  type Phase,
} from './reducer.ts'
import { selectOpenQuestion, selectRuns, selectTasks } from './selectors.ts'
import type { UiEvent } from './types.ts'

const statuses = (state: MissionState) =>
  Object.fromEntries(selectTasks(selectRuns(state)[0]).map((task) => [task.id, task.status]))

describe('every fixture', () => {
  it('has fixtures to test', () => {
    expect(FIXTURE_NAMES.length).toBeGreaterThanOrEqual(3)
  })

  it.each(FIXTURE_NAMES)('%s is a well-formed, internally consistent stream', (name) => {
    const events = loadFixture(name)

    expect(events[0].type).toBe('session.started')
    events.forEach((event, index) => {
      expect(event.seq).toBe(index + 1)
      if (index > 0) expect(event.t).toBeGreaterThanOrEqual(events[index - 1].t)
    })

    // Every event that names a task must name one the reducer already knows.
    let state = createInitialState()
    for (const event of events) {
      if ('taskId' in event && event.taskId && 'runId' in event) {
        expect(state.runs[event.runId]?.tasks[event.taskId], `${event.type} -> ${event.taskId}`).toBeDefined()
      }
      state = reduce(state, event)
    }

    const run = selectRuns(state)[0]
    expect(run.phase).toBe('finished')
    expect(run.finished).not.toBeNull()
    expect(state.lastSeq).toBe(events.length)
    // Nothing is left half-done after the run ends.
    for (const task of selectTasks(run)) {
      expect(['running', 'verifying', 'pending']).not.toContain(task.status)
    }
  })
})

describe('partial-rotation.llm-replan', () => {
  const events = loadFixture('partial-rotation.llm-replan')
  const state = reduceAll(events)
  const run = selectRuns(state)[0]

  it('recovers: one deviated task, one correction, a second plan version', () => {
    expect(statuses(state)).toEqual({
      t1: 'verified',
      t2: 'verified',
      t3: 'deviated',
      t3b: 'verified',
      t4: 'verified',
    })
    expect(run.taskOrder).toEqual(['t1', 't2', 't3', 't3b', 't4'])
    expect(run.plan?.version).toBe(2)
    expect(run.corrections).toBe(1)
    expect(run.tasks['t3b'].introducedIn).toBe(2)
    expect(run.tasks['t3b'].attempt).toBe(1)
  })

  it('records each plan revision with what it added and removed', () => {
    expect(run.revisions).toHaveLength(2)
    expect(run.revisions[0]).toMatchObject({ version: 1, added: ['t1', 't2', 't3', 't4'], removed: [] })
    expect(run.revisions[1]).toMatchObject({
      version: 2,
      reason: 'Task 3 stopped at 58° of 90°',
      added: ['t3b'],
      removed: [],
    })
    // The correction and the revision it caused share a moment, so the UI can link them.
    expect(run.tasks['t3'].correction?.at).toBe(run.revisions[1].t)
  })

  it('records the diagnosis, the correction, and the injected fault on the failed task', () => {
    const t3 = run.tasks['t3']
    expect(t3.observed).toBe(58)
    expect(t3.residual).toBe(32)
    expect(t3.diagnosis?.failure).toBe('partial')
    expect(t3.correction).toMatchObject({ source: 'llm', kind: 'replan', attempt: 1 })
    expect(t3.faults).toHaveLength(1)
    expect(run.fault?.id).toBe('partial_rotation_64')
  })

  it('accounts for LLM time and notes', () => {
    expect(run.llmCalls).toBe(2)
    expect(run.llmMs).toBe(9800)
    expect(run.thinking).toBeNull()
    expect(run.notes).toHaveLength(1)
    expect(run.notes[0].afterTaskId).toBe('t3')
  })

  it('reports success and agrees with ground truth', () => {
    expect(run.finished).toMatchObject({ outcome: 'success', truth: 'success' })
    expect(run.finished?.stats).toMatchObject({ corrections: 1, safetyRejections: 0, llmMs: 9800 })
  })

  it('moves through the loop phases in order', () => {
    const phases: Phase[] = []
    let current = createInitialState()
    for (const event of events) {
      current = reduce(current, event)
      const phase = current.runs['run_1']?.phase
      if (phase && phases.at(-1) !== phase) phases.push(phase)
    }
    expect(phases).toEqual([
      'planning',
      'executing',
      'verifying',
      'executing',
      'verifying',
      'executing',
      'verifying',
      'diagnosing',
      'correcting',
      'executing',
      'verifying',
      'executing',
      'verifying',
      'executing',
      'finished',
    ])
  })

  it('buffers telemetry and ground truth, with markers for the recorder chart', () => {
    expect(run.telemetry.length).toBeGreaterThan(100)
    expect(run.truth.length).toBe(run.telemetry.length)
    expect(run.truth.at(-1)?.yawDeg).toBe(90)
    expect(run.telemetry.at(-1)?.flightState).toBe('landed')
    expect(run.markers.filter((marker) => marker.kind === 'command')).toHaveLength(5)
    expect(run.markers.filter((marker) => marker.kind === 'fault')).toHaveLength(1)
    expect(run.markers.find((marker) => marker.kind === 'verify' && marker.taskId === 't3')?.ok).toBe(false)
  })
})

describe('partial-rotation.open-loop', () => {
  const state = reduceAll(loadFixture('partial-rotation.open-loop'))
  const run = selectRuns(state)[0]

  it('never verifies, so the failure is silent', () => {
    expect(Object.values(statuses(state))).toEqual(['unverified', 'unverified', 'unverified', 'unverified'])
    expect(run.corrections).toBe(0)
    expect(run.tasks['t3'].diagnosis).toBeUndefined()
  })

  it('claims success while ground truth says failed', () => {
    expect(run.finished).toMatchObject({ outcome: 'success', truth: 'failed' })
    expect(run.finished?.truthDetail).toMatch(/58/)
  })
})

describe('limit-conflict.rule-based', () => {
  const state = reduceAll(loadFixture('limit-conflict.rule-based'))
  const run = selectRuns(state)[0]

  it('blocks the climb, replaces the rotation, and lands', () => {
    expect(statuses(state)).toEqual({ t1: 'verified', t2: 'blocked', t3: 'replaced', t4: 'verified' })
    // Replaced tasks keep their old position so the UI can show them struck through.
    expect(run.taskOrder).toEqual(['t1', 't2', 't3', 't4'])
    expect(run.safetyRejections).toBe(1)
    expect(run.tasks['t2'].safety).toMatchObject({ verdict: 'rejected', rule: 'altitude_limit' })
    expect(run.tasks['t2'].commands).toHaveLength(0)
  })

  it('records the dropped rotation as removed in the revision', () => {
    expect(run.revisions[1]).toMatchObject({ version: 2, reason: 'Rule: land and report', added: [], removed: ['t3'] })
  })

  it('records a rule-sourced correction and a failed outcome', () => {
    expect(run.tasks['t2'].correction).toMatchObject({ source: 'rule', kind: 'land_and_report' })
    expect(run.finished).toMatchObject({ outcome: 'failed', truth: 'failed' })
  })
})

describe('sim-square.rule-based (recorded from the flight server)', () => {
  const state = reduceAll(loadFixture('sim-square.rule-based'))
  const run = selectRuns(state)[0]

  it('flies the square: turns verified, moves confirmed but not measured', () => {
    const tasks = selectTasks(run)
    expect(tasks.map((task) => task.action.kind)).toEqual([
      'takeoff', 'move', 'rotate', 'move', 'rotate', 'move', 'rotate', 'move', 'rotate', 'land',
    ])
    for (const task of tasks) {
      expect(task.status).toBe(task.action.kind === 'move' ? 'unverified' : 'verified')
    }
  })

  it('reports success, agrees with ground truth, and has telemetry for the recorder', () => {
    expect(state.session?.mode).toBe('sim')
    expect(run.finished).toMatchObject({ outcome: 'success', truth: 'success' })
    expect(run.telemetry.length).toBeGreaterThan(50)
    expect(run.truth.length).toBe(run.telemetry.length)
  })
})

describe('mergeTaskOrder', () => {
  it('inserts new tasks before the next surviving task', () => {
    expect(mergeTaskOrder(['a', 'b', 'c'], ['a', 'b', 'x', 'c'])).toEqual(['a', 'b', 'x', 'c'])
  })

  it('keeps removed tasks at their old position', () => {
    expect(mergeTaskOrder(['a', 'b', 'c'], ['a', 'c'])).toEqual(['a', 'b', 'c'])
  })

  it('appends tasks that come after everything known', () => {
    expect(mergeTaskOrder(['a'], ['a', 'b', 'c'])).toEqual(['a', 'b', 'c'])
  })

  it('handles an empty previous order', () => {
    expect(mergeTaskOrder([], ['a', 'b'])).toEqual(['a', 'b'])
  })

  it('does not duplicate ids when the new plan reorders survivors', () => {
    const merged = mergeTaskOrder(['a', 'b', 'c'], ['c', 'a', 'b'])
    expect([...merged].sort()).toEqual(['a', 'b', 'c'])
  })
})

describe('reduce edge cases', () => {
  const events = loadFixture('partial-rotation.llm-replan')

  it('ignores events at or below lastSeq (safe for resume)', () => {
    const head = events.slice(0, 120)
    const once = reduceAll(head)
    const again = reduceAll(head.slice(60), once)
    expect(again).toBe(once)
  })

  it('discards earlier state when a new session starts', () => {
    const first = reduceAll(events.slice(0, 80))
    const restarted = reduce(first, events[0])
    expect(restarted.runOrder).toEqual([])
    expect(restarted.lastSeq).toBe(1)
  })

  it('skips a task that was still running when the run finished (a stop)', () => {
    const plan: UiEvent[] = [
      events[0],
      { seq: 2, t: 1, type: 'run.started', runId: 'r1', instruction: 'hover', strategy: 'rule_based', retryCap: 1 },
      {
        seq: 3,
        t: 2,
        type: 'plan.created',
        runId: 'r1',
        plan: {
          id: 'p1',
          version: 1,
          requiresApproval: false,
          tasks: [
            { id: 't1', action: { kind: 'hover', seconds: 30 }, label: 'Hover 30 s', verifiable: false },
            { id: 't2', action: { kind: 'land' }, label: 'Land', verifiable: true },
          ],
        },
      },
      { seq: 4, t: 3, type: 'task.started', runId: 'r1', taskId: 't1', attempt: 0, expected: null },
      {
        seq: 5,
        t: 9,
        type: 'run.finished',
        runId: 'r1',
        outcome: 'stopped',
        report: 'Stopped by the operator.',
        truth: null,
        stats: { totalMs: 8, llmMs: 0, flightMs: 6, corrections: 0, safetyRejections: 0 },
      },
    ]
    const run = reduceAll(plan).runs.r1
    expect(run.tasks.t1).toMatchObject({ status: 'stopped', finishedAt: 9 })
    expect(run.tasks.t2.status).toBe('skipped')
  })

  it('ignores events for a run it has never seen', () => {
    const state = reduceAll(events.slice(0, 1))
    const stray: UiEvent = {
      seq: 2,
      t: 10,
      type: 'telemetry.sample',
      runId: 'ghost',
      altitudeCm: 1,
      yawDeg: 1,
      batteryPct: 90,
      flightState: 'hovering',
    }
    const next = reduce(state, stray)
    expect(next.runs).toEqual({})
    expect(next.lastSeq).toBe(2)
  })

  it('caps the telemetry buffer', () => {
    let state = reduceAll(events.slice(0, events.findIndex((event) => event.type === 'run.started') + 1))
    for (let i = 0; i < MAX_SERIES_POINTS + 25; i++) {
      state = reduce(state, {
        seq: state.lastSeq + 1,
        t: 10_000 + i,
        type: 'telemetry.sample',
        runId: 'run_1',
        altitudeCm: i,
        yawDeg: 0,
        batteryPct: 90,
        flightState: 'hovering',
      })
    }
    const telemetry = state.runs['run_1'].telemetry
    expect(telemetry).toHaveLength(MAX_SERIES_POINTS)
    expect(telemetry.at(-1)?.altitudeCm).toBe(MAX_SERIES_POINTS + 24)
  })

  it('keeps unrelated slices referentially stable when only telemetry changes', () => {
    const base = reduceAll(events.slice(0, 200))
    const next = reduce(base, {
      seq: base.lastSeq + 1,
      t: base.now + 200,
      type: 'telemetry.sample',
      runId: 'run_1',
      altitudeCm: 50,
      yawDeg: 0,
      batteryPct: 90,
      flightState: 'hovering',
    })
    expect(next.runs['run_1'].tasks).toBe(base.runs['run_1'].tasks)
    expect(next.links).toBe(base.links)
  })
})


it('retains simulator world poses and still accepts old truth samples', () => {
  const fixture = loadFixture('partial-rotation.llm-replan')
  const state = reduceAll(fixture)
  const runId = state.runOrder[0]
  const next = reduce(state, {
    type: 'truth.sample', seq: state.lastSeq + 1, t: state.now + 1, runId,
    altitudeCm: 120, yawDeg: 0, xCm: 125, yCm: -50, headingDeg: 90, flying: true, pitchDeg: -5, rollDeg: 3,
  })
  expect(next.runs[runId].truth.at(-1)).toMatchObject({ xCm: 125, yCm: -50, headingDeg: 90, flying: true, pitchDeg: -5, rollDeg: 3 })
  const old = reduce(next, {
    type: 'truth.sample', seq: next.lastSeq + 1, t: next.now + 1, runId, altitudeCm: 100, yawDeg: 0,
  })
  expect(old.runs[runId].truth.at(-1)?.xCm).toBeUndefined()
})

describe('chat.titled', () => {
  it('only advances the sequence: the name is for the mission list, not the mission', () => {
    const before = reduceAll(loadFixture('partial-rotation.llm-replan'))
    const after = reduce(before, { type: 'chat.titled', seq: before.lastSeq + 1, t: before.now, chatId: 'c1', title: 'Square flight' })
    expect(after).toEqual({ ...before, lastSeq: before.lastSeq + 1 })
  })
})

describe('questions', () => {
  const start = (): MissionState => {
    const base = reduceAll(loadFixture('partial-rotation.llm-replan').slice(0, 1))
    return reduce(base, {
      type: 'run.started', seq: 2, t: 1, runId: 'q1', instruction: 'fly up 1000 meter',
      strategy: 'llm_replan', retryCap: 1,
    })
  }
  const asked = (state: MissionState): MissionState =>
    reduce(state, {
      type: 'question.asked', seq: 3, t: 1200, runId: 'q1', questionId: 'q1',
      text: 'What height?', options: ['1 m', '2 m'], timeoutS: 120,
    })

  it('waits for the answer, and the next user message is that answer', () => {
    const waiting = asked(start())
    expect(waiting.runs['q1'].phase).toBe('awaiting_reply')
    expect(selectOpenQuestion(waiting.runs['q1'])).toMatchObject({ text: 'What height?', options: ['1 m', '2 m'] })

    const answered = reduce(waiting, { type: 'message.user', seq: 4, t: 5000, runId: 'q1', text: '2 m' })
    expect(answered.runs['q1'].phase).toBe('planning')
    expect(answered.runs['q1'].questions[0].answer).toBe('2 m')
    expect(selectOpenQuestion(answered.runs['q1'])).toBeUndefined()
  })

  it('keeps an unanswered question when the run ends, with no question open', () => {
    const ended = reduce(asked(start()), {
      type: 'run.finished', seq: 4, t: 121_000, runId: 'q1', outcome: 'stopped',
      report: 'No answer in 2 minutes; nothing was flown.', truth: null,
      stats: { totalMs: 121_000, llmMs: 1200, flightMs: 0, corrections: 0, safetyRejections: 0 },
    })
    expect(ended.runs['q1'].phase).toBe('finished')
    expect(ended.runs['q1'].questions).toHaveLength(1)
    expect(ended.runs['q1'].questions[0].answer).toBeUndefined()
    expect(selectOpenQuestion(ended.runs['q1'])).toBeUndefined()
  })

  it('does not treat steering during a flight as an answer', () => {
    const steered = reduce(start(), { type: 'message.user', seq: 3, t: 10, runId: 'q1', text: 'slower' })
    expect(steered.runs['q1'].questions).toEqual([])
    expect(steered.runs['q1'].phase).toBe('planning')
  })
})

describe('session.started benchmark flag', () => {
  it('records benchmark episodes and clears the flag when an interactive session starts', () => {
    const episode = reduce(createInitialState(), {
      type: 'session.started',
      seq: 1,
      t: 0,
      schemaVersion: 1,
      mode: 'sim',
      limits: { maxAltitudeCm: 300, minBatteryPct: 20 },
      benchmark: true,
    })
    expect(episode.session?.benchmark).toBe(true)
    const idle = reduce(episode, {
      type: 'session.started',
      seq: 1,
      t: 0,
      schemaVersion: 1,
      mode: 'sim',
      limits: { maxAltitudeCm: 300, minBatteryPct: 20 },
    })
    expect(idle.session?.benchmark).toBeUndefined()
  })
})

describe('a revised plan', () => {
  const base = { runId: 'r1', t: 1 }
  const plan = (version: number, ids: string[], requiresApproval: boolean) => ({
    id: 'p1',
    version,
    requiresApproval,
    tasks: ids.map((id) => ({ id, action: { kind: 'land' as const }, label: id, verifiable: true })),
  })
  const events = (requiresApproval: boolean): UiEvent[] => [
    { type: 'session.started', seq: 1, t: 0, schemaVersion: 1, mode: 'real', limits: { maxAltitudeCm: 250, minBatteryPct: 20 } },
    { ...base, type: 'run.started', seq: 2, instruction: 'x', strategy: 'llm_replan', retryCap: 2 },
    { ...base, type: 'plan.created', seq: 3, plan: plan(1, ['t1', 't2'], false) },
    { ...base, type: 'plan.revised', seq: 4, plan: plan(2, ['t1', 't3'], requiresApproval), reason: 'It failed' },
  ]

  it('waits for approval when the backend asks for it, then flies', () => {
    const waiting = reduceAll(events(true))
    expect(waiting.runs.r1.phase).toBe('awaiting_approval')
    expect(waiting.runs.r1.tasks.t2.status).toBe('replaced')
    const approved = reduce(waiting, { ...base, type: 'plan.approved', seq: 5, planId: 'p1', by: 'user' })
    expect(approved.runs.r1.phase).toBe('executing')
  })

  it('flies at once otherwise', () => {
    expect(reduceAll(events(false)).runs.r1.phase).toBe('executing')
  })
})

describe('a recorded recovery', () => {
  const run = selectRuns(reduceAll(loadFixture('sim-recovery.llm-replan')))[0]

  it('keeps the failed step, strikes out the steps it replaced, and finishes the new ones', () => {
    expect(selectTasks(run).map((task) => [task.id, task.status])).toEqual([
      ['t1', 'verified'],
      ['t2', 'deviated'],
      ['t3', 'replaced'],
      ['t4', 'replaced'],
      ['t5', 'verified'],
      ['t6', 'unverified'],
      ['t7', 'verified'],
    ])
    expect(run.tasks.t2.correction).toMatchObject({ source: 'llm', kind: 'replan', attempt: 1 })
    expect(run.tasks.t2.faults).toHaveLength(2)
    expect(run.finished?.truth).toBe('success')
  })
})
