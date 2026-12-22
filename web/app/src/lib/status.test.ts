import { describe, expect, it } from 'vitest'
import { createInitialState, reduce, reduceAll, type UiEvent } from '@/events'
import { loadFixture } from '@/sources/fixtures'
import { activeRun, droneStatus, isAirborne, missionPadValue, missionTitle, visibleRunIds } from './status.ts'

const events = loadFixture('partial-rotation.llm-replan')
const upTo = (predicate: (event: UiEvent) => boolean) => reduceAll(events.slice(0, events.findIndex(predicate) + 1))

describe('what a New mission page needs to know of the mission before it', () => {
  it('knows a run that is still going, and a drone in the air', () => {
    const flying = upTo((e) => e.type === 'diagnosis.created')
    expect(activeRun(flying)?.id).toBe('run_1')
    expect(isAirborne(flying)).toBe(true)
  })

  it('sees neither before a run nor after one that landed', () => {
    for (const mission of [createInitialState(), reduceAll(events)]) {
      expect(activeRun(mission)).toBeUndefined()
      expect(isAirborne(mission)).toBe(false)
    }
  })
})

describe('droneStatus', () => {
  it('is unknown before any session', () => {
    expect(droneStatus(createInitialState())).toEqual({ tone: 'unknown', label: 'No session' })
  })

  it('waits for the drone link after the session starts', () => {
    expect(droneStatus(reduceAll(events.slice(0, 1)))).toEqual({
      tone: 'unknown',
      label: 'Waiting for the drone link',
    })
  })

  it('is ok and says "Connected" before telemetry arrives', () => {
    expect(droneStatus(reduceAll(events.slice(0, 4)))).toEqual({ tone: 'ok', label: 'Connected' })
  })

  it('stays "Connected" while the drone flies: what it is doing is in the live panel', () => {
    expect(droneStatus(upTo((e) => e.type === 'diagnosis.created'))).toEqual({ tone: 'ok', label: 'Connected' })
  })

  it('warns when the link degrades and shows danger when it is lost', () => {
    const base = reduceAll(events.slice(0, 4))
    const linkEvent = (state: 'degraded' | 'down'): UiEvent => ({
      seq: base.lastSeq + 1,
      t: base.now,
      type: 'link.status',
      link: 'pi_drone',
      state,
    })
    expect(droneStatus(reduce(base, linkEvent('degraded')))).toEqual({ tone: 'warn', label: 'Link degraded' })
    expect(droneStatus(reduce(base, linkEvent('down')))).toEqual({ tone: 'danger', label: 'Not connected' })
  })

  it('lets a safety stop override a healthy link', () => {
    const base = reduceAll(events.slice(0, 4))
    const stop = (state: 'holding' | 'landing' | 'killed'): UiEvent => ({
      seq: base.lastSeq + 1,
      t: base.now,
      type: 'safety.state',
      state,
      source: 'hardware',
    })
    expect(droneStatus(reduce(base, stop('holding')))).toEqual({ tone: 'warn', label: 'Holding position' })
    expect(droneStatus(reduce(base, stop('killed')))).toEqual({ tone: 'danger', label: 'Emergency stop sent' })
  })
})

describe('missionTitle', () => {
  it('is a placeholder with no run', () => {
    expect(missionTitle(createInitialState())).toBe('New mission')
  })

  it('uses the scenario name when it is known', () => {
    expect(missionTitle(reduceAll(events))).toBe('Partial rotation')
  })

  it('falls back to the instruction, shortened', () => {
    const state = reduceAll(events)
    const run = state.runs['run_1']
    const custom = {
      ...state,
      runs: {
        ...state.runs,
        run_1: { ...run, scenarioId: undefined, instruction: 'Take off, go up 50 cm, rotate right 90 degrees, then land.' },
      },
    }
    const title = missionTitle(custom)
    expect(title.length).toBeLessThanOrEqual(36)
    expect(title.endsWith('…')).toBe(true)
  })

  it('names the mission after the first run shown', () => {
    const state = reduceAll(events)
    expect(missionTitle(state, 'run_9')).toBe('New mission')
  })
})

describe('visibleRunIds', () => {
  const run = (chatId?: string) => ({ chatId }) as never
  const mission = (runs: Record<string, string | undefined>) =>
    ({ ...createInitialState(), runOrder: Object.keys(runs), runs: Object.fromEntries(Object.entries(runs).map(([id, chat]) => [id, run(chat)])) })

  it('shows every run when runs carry no chat', () => {
    expect(visibleRunIds(mission({ r1: undefined, r2: undefined }))).toEqual(['r1', 'r2'])
    expect(visibleRunIds(mission({ r1: undefined, r2: undefined }), 1)).toEqual(['r2'])
  })

  it("shows only the latest chat's runs", () => {
    expect(visibleRunIds(mission({ r1: 'a', r2: 'b', r3: 'b' }))).toEqual(['r2', 'r3'])
    expect(visibleRunIds(mission({ r1: 'a', r2: 'a' }), 2)).toEqual([])
  })

  it('shows a resumed chat from its re-sent runs on, so nothing shows twice', () => {
    // r1, r2: chat a as first flown; r3: chat b; then a resumed (r4, r5 re-sent) and r6 new.
    const state = { ...mission({ r1: 'a', r2: 'a', r3: 'b', r4: 'a', r5: 'a', r6: 'a' }), resumedAt: { a: 3 } }
    expect(visibleRunIds(state)).toEqual(['r4', 'r5', 'r6'])
    expect(visibleRunIds(state, 5)).toEqual(['r6'])
  })

  it('records where a chat was resumed', () => {
    const start = reduceAll(events.slice(0, events.findIndex((event) => event.type === 'run.started') + 1))
    const after = reduce(start, { type: 'chat.resumed', seq: start.lastSeq + 1, t: start.now, chatId: 'a' })
    expect(after.resumedAt).toEqual({ a: start.runOrder.length })
  })

  it('hides non-interactive benchmark episodes from mission threads', () => {
    const state = {
      ...mission({ r1: undefined }),
      session: { schemaVersion: 1, mode: 'sim' as const, limits: { maxAltitudeCm: 300, minBatteryPct: 20 }, benchmark: true },
    }
    expect(visibleRunIds(state)).toEqual([])
  })
})

describe('the mission pad reading', () => {
  it('shows the pad in view, none, or no reading', () => {
    expect([3, null, undefined].map(missionPadValue)).toEqual(['3', 'None', '—'])
  })

  it('follows the latest telemetry sample, and older logs have no reading', () => {
    let state = reduceAll(events.slice(0, events.findIndex((event) => event.type === 'run.started') + 1))
    const sample = (missionPad?: number | null) => {
      state = reduce(state, {
        seq: state.lastSeq + 1, t: state.now + 200, type: 'telemetry.sample', runId: 'run_1',
        altitudeCm: 80, yawDeg: 0, batteryPct: 90, flightState: 'hovering', missionPad,
      })
      return missionPadValue(state.runs['run_1'].telemetry.at(-1)?.missionPad)
    }
    expect([sample(2), sample(null), sample()]).toEqual(['2', 'None', '—'])
  })
})
