import { beforeEach, describe, expect, it } from 'vitest'
import { loadFixture } from '@/sources/fixtures'
import { reduceAll } from '@/events'
import { useMissionStore } from './mission.ts'
import { fixturePlayer, usePlayerStore } from './player.ts'

const NAME = 'partial-rotation.llm-replan'

/** A recording, loaded into the player the store wraps, as tests drive it. */
function load(name: string): void {
  fixturePlayer.load(loadFixture(name))
  usePlayerStore.setState({ fixture: name })
}

describe('mission and player stores', () => {
  beforeEach(() => {
    load(NAME)
  })

  it('shows the run as it starts, instruction included, right after a log is loaded', () => {
    const { fixture, status, position, total } = usePlayerStore.getState()
    expect(fixture).toBe(NAME)
    expect(status).toBe('paused')
    expect(position).toBe(3200)
    expect(useMissionStore.getState().mission.runs['run_1'].instruction).toMatch(/take off/i)
    expect(total).toBeGreaterThan(100)
    expect(useMissionStore.getState().mission.session?.mode).toBe('sim')
  })

  it('feeds the mission store as the player advances', () => {
    usePlayerStore.getState().seek(20_000)
    const run = useMissionStore.getState().mission.runs['run_1']
    expect(run.tasks['t3'].status).toBe('deviated')
    expect(usePlayerStore.getState().position).toBe(20_000)
  })

  it('matches the pure reducer at the end of the log', () => {
    fixturePlayer.play()
    fixturePlayer.tick(1_000_000)
    expect(useMissionStore.getState().mission).toEqual(reduceAll(loadFixture(NAME)))
    expect(usePlayerStore.getState().status).toBe('ended')
  })

  it('rebuilds state when seeking backwards', () => {
    usePlayerStore.getState().seek(26_000)
    expect(useMissionStore.getState().mission.runs['run_1'].taskOrder).toContain('t3b')
    usePlayerStore.getState().seek(10_000)
    expect(useMissionStore.getState().mission.runs['run_1'].taskOrder).not.toContain('t3b')
  })

  it('switching logs replaces the previous run', () => {
    usePlayerStore.getState().seek(20_000)
    load('limit-conflict.rule-based')
    const { mission } = useMissionStore.getState()
    expect(usePlayerStore.getState().fixture).toBe('limit-conflict.rule-based')
    expect(mission.runOrder).toEqual(['run_1'])
    expect(mission.runs['run_1'].instruction).toMatch(/go up 2 m/i)
    expect(mission.runs['run_1'].tasks).toEqual({})
  })

  it('a saved mission opens finished', () => {
    usePlayerStore.getState().loadEvents('chat:abc', loadFixture(NAME))
    expect(usePlayerStore.getState()).toMatchObject({ fixture: 'chat:abc', status: 'ended' })
    expect(useMissionStore.getState().mission).toEqual(reduceAll(loadFixture(NAME)))
  })

  it('unload clears the mission, as for a new mission', () => {
    usePlayerStore.getState().seek(20_000)
    usePlayerStore.getState().unload()
    expect(useMissionStore.getState().mission.runOrder).toEqual([])
    expect(useMissionStore.getState().mission.session).toBeNull()
    expect(usePlayerStore.getState()).toMatchObject({ fixture: null, status: 'idle' })
  })

  it('keeps task data referentially stable while only telemetry changes', () => {
    usePlayerStore.getState().seek(8_000)
    const before = useMissionStore.getState().mission.runs['run_1']
    usePlayerStore.getState().seek(8_400)
    const after = useMissionStore.getState().mission.runs['run_1']
    expect(after.telemetry.length).toBeGreaterThan(before.telemetry.length)
    expect(after.tasks).toBe(before.tasks)
    expect(after.taskOrder).toBe(before.taskOrder)
  })
})

describe('new mission page', () => {
  it('keeps its pre-flight progress when "New mission" is pressed again', () => {
    usePlayerStore.getState().unload()
    const { mission } = useMissionStore.getState()
    useMissionStore.getState().push([
      { seq: mission.lastSeq + 1, t: 10, type: 'preflight.check', check: 'battery', state: 'pass' },
    ])
    usePlayerStore.getState().unload()
    expect(useMissionStore.getState().mission.preflight.battery?.state).toBe('pass')
  })
})
