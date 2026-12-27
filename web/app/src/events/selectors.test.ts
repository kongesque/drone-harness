import { describe, expect, it } from 'vitest'
import { loadFixture } from '../sources/fixtures.ts'
import { createInitialState, reduceAll } from './reducer.ts'
import type { UiEvent } from './types.ts'
import {
  foundInView,
  isPreflightReady,
  liveObservation,
  loopStep,
  selectActiveTask,
  selectRuns,
  selectTasks,
  taskProgress,
  wrapDeg,
} from './selectors.ts'

describe('wrapDeg', () => {
  it.each([
    [0, 0],
    [190, -170],
    [-190, 170],
    [180, 180],
    [-180, 180],
    [360, 0],
    [-90, -90],
  ])('wraps %d to %d', (input, expected) => {
    expect(wrapDeg(input)).toBe(expected)
  })
})

describe('loopStep', () => {
  it('maps phases onto Observe, Verify, Diagnose, Correct', () => {
    expect(loopStep('executing')).toBe('observe')
    expect(loopStep('verifying')).toBe('verify')
    expect(loopStep('diagnosing')).toBe('diagnose')
    expect(loopStep('correcting')).toBe('correct')
    expect(loopStep('planning')).toBeNull()
    expect(loopStep('finished')).toBeNull()
  })
})

describe('taskProgress', () => {
  const events = loadFixture('partial-rotation.llm-replan')

  it('counts only live tasks, so a revised plan reads "step 4 of 5"', () => {
    const stop = events.findIndex((e) => e.type === 'verify.result' && e.taskId === 't3b')
    const run = selectRuns(reduceAll(events.slice(0, stop)))[0]
    expect(taskProgress(run)).toEqual({ index: 4, total: 5 })
  })

  it('is null before any task starts and after the run ends', () => {
    const early = selectRuns(reduceAll(events.slice(0, events.findIndex((e) => e.type === 'plan.created'))))[0]
    expect(taskProgress(early)).toBeNull()
    expect(taskProgress(selectRuns(reduceAll(events))[0])).toBeNull()
  })

  it('does not count replaced tasks', () => {
    const log = loadFixture('limit-conflict.rule-based')
    const stop = log.findIndex((e) => e.type === 'verify.started' && e.taskId === 't4')
    const run = selectRuns(reduceAll(log.slice(0, stop + 1)))[0]
    // t3 was replaced, so the landing is step 3 of 3, not 4 of 4.
    expect(run.tasks['t3'].status).toBe('replaced')
    expect(taskProgress(run)).toEqual({ index: 3, total: 3 })
  })
})

describe('isPreflightReady', () => {
  it('is false before any check and true once every check passed', () => {
    expect(isPreflightReady(createInitialState())).toBe(false)
    expect(isPreflightReady(reduceAll(loadFixture('partial-rotation.llm-replan')))).toBe(true)
  })
})

describe('liveObservation', () => {
  const events = loadFixture('partial-rotation.llm-replan')
  const indexOf = (predicate: (e: (typeof events)[number]) => boolean) => events.findIndex(predicate)

  it('shows the stalled rotation while task t3 is verifying', () => {
    // Stop right before the verifier reports on t3.
    const stop = indexOf((e) => e.type === 'verify.result' && e.taskId === 't3')
    const state = reduceAll(events.slice(0, stop))
    const run = selectRuns(state)[0]
    const task = selectActiveTask(run)

    expect(task?.id).toBe('t3')
    expect(task?.status).toBe('verifying')
    const live = liveObservation(run, task!)
    expect(live?.metric).toBe('yaw_delta_deg')
    expect(live?.target).toBe(90)
    expect(live!.observed).toBeGreaterThan(56)
    expect(live!.observed).toBeLessThan(60)
    expect(live?.withinTolerance).toBe(false)
  })

  it('measures the follow-up rotation relative to its own baseline', () => {
    const stop = indexOf((e) => e.type === 'verify.result' && e.taskId === 't3b')
    const run = selectRuns(reduceAll(events.slice(0, stop)))[0]
    const task = run.tasks['t3b']
    const live = liveObservation(run, task)

    expect(task.expected?.baseline).toBe(58)
    expect(live!.observed).toBeGreaterThan(30)
    expect(live!.observed).toBeLessThan(34)
    expect(live?.withinTolerance).toBe(true)
  })

  it('returns null for a task without an expectation', () => {
    const run = selectRuns(reduceAll(loadFixture('partial-rotation.open-loop')))[0]
    expect(liveObservation(run, selectTasks(run)[0])).toBeNull()
  })

  it('returns null for a distance, which only mission pads measure, once the move is over', () => {
    const stop = indexOf((e) => e.type === 'verify.result' && e.taskId === 't3')
    const run = selectRuns(reduceAll(events.slice(0, stop)))[0]
    const task = run.tasks['t3']
    const distance = { ...task, expected: { metric: 'distance_cm' as const, target: 100, tolerance: 20 } }
    expect(liveObservation(run, distance)).toBeNull()
  })
})

describe('foundInView', () => {
  const found = (after: UiEvent[] = [], seen: object = { seen: 'blue bottle', confidence: 0.8, box: [0.4, 0.3, 0.5, 0.6] }) => {
    let seq = 0
    const events = [
      { type: 'session.started', schemaVersion: 1, mode: 'sim', room: 'living-room', limits: { maxAltitudeCm: 250, minBatteryPct: 20 } },
      { type: 'run.started', runId: 'r1', instruction: 'Find my blue bottle.', strategy: 'llm_replan', retryCap: 2, room: 'living-room' },
      {
        type: 'plan.created', runId: 'r1', plan: {
          id: 'p1', version: 1, tasks: [{ id: 't1', action: { kind: 'find', things: ['blue bottle'] }, label: 'Find a blue bottle', verifiable: true }],
        },
      },
      { type: 'task.started', runId: 'r1', taskId: 't1', attempt: 1, expected: null },
      { type: 'truth.sample', runId: 'r1', altitudeCm: 100, yawDeg: 0, xCm: 0, yCm: 0, headingDeg: 196, flying: true },
      { type: 'find.look', runId: 'r1', taskId: 't1', look: null, of: 8, headingDeg: 196, check: true, image: null, ...seen },
      { type: 'verify.result', runId: 'r1', taskId: 't1', verdict: 'verified', expected: null, observed: null, residual: null },
      ...after,
    ].map((event) => ({ ...event, seq: ++seq, t: seq * 100 })) as UiEvent[]
    return foundInView(reduceAll(events))
  }
  const truth = (extra: object) => ({ type: 'truth.sample', runId: 'r1', altitudeCm: 100, yawDeg: 0, xCm: 0, yCm: 0, headingDeg: 196, flying: true, ...extra }) as unknown as UiEvent

  it('keeps the box of a found thing while the drone hovers', () => {
    expect(found()?.seen).toBe('blue bottle')
    expect(found([truth({ xCm: 2, headingDeg: 195.5 })])?.box).toEqual([0.4, 0.3, 0.5, 0.6])
  })

  it('drops it once the drone turns, moves or climbs', () => {
    for (const moved of [{ headingDeg: 190 }, { xCm: 20 }, { altitudeCm: 120 }]) expect(found([truth(moved)])).toBeUndefined()
  })

  it('has none when nothing was seen', () => {
    expect(found([], {})).toBeUndefined()
  })
})
