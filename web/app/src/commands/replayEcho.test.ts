import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { loadFixture } from '@/sources/fixtures'
import { useMissionStore } from '@/store/mission'
import { fixturePlayer, usePlayerStore } from '@/store/player'
import { PREFLIGHT_REQUIRED } from '@/lib/preflight'
import { ACK_DELAY_MS, createReplayEcho } from './replayEcho.ts'

const echo = createReplayEcho()
const mission = () => useMissionStore.getState().mission

/** A new-mission page whose pre-flight has fully passed: the recording's first two seconds. */
function openNewMissionWithPreflightPassed() {
  usePlayerStore.getState().unload()
  useMissionStore.getState().replace(loadFixture('partial-rotation.llm-replan').filter((event) => event.t <= 2000))
}

describe('replay echo', () => {
  beforeEach(() => {
    vi.useFakeTimers()
    usePlayerStore.getState().load('partial-rotation.llm-replan')
    fixturePlayer.seek(10_000)
    fixturePlayer.play()
  })

  afterEach(() => {
    vi.useRealTimers()
  })

  it('pauses the recording at once and acknowledges a hold a moment later', () => {
    echo.send({ type: 'safety.stop', action: 'hold' })
    expect(fixturePlayer.snapshot.status).toBe('paused')
    expect(mission().safety.state).toBe('normal')

    vi.advanceTimersByTime(ACK_DELAY_MS)
    expect(mission().safety).toMatchObject({ state: 'holding', source: 'ui' })
  })

  it('maps land and kill to their states', () => {
    echo.send({ type: 'safety.stop', action: 'land' })
    vi.advanceTimersByTime(ACK_DELAY_MS)
    expect(mission().safety.state).toBe('landing')

    echo.send({ type: 'safety.stop', action: 'kill' })
    vi.advanceTimersByTime(ACK_DELAY_MS)
    expect(mission().safety.state).toBe('killed')
  })

  it('keeps applying recorded events after the acknowledgement', () => {
    echo.send({ type: 'safety.stop', action: 'hold' })
    vi.advanceTimersByTime(ACK_DELAY_MS)
    const acknowledgedAt = mission().lastSeq
    const samples = mission().runs['run_1'].telemetry.length

    // Resuming the recording must not be blocked by the half-step sequence number.
    fixturePlayer.play()
    fixturePlayer.tick(3000)
    expect(mission().lastSeq).toBeGreaterThan(acknowledgedAt)
    expect(mission().runs['run_1'].telemetry.length).toBeGreaterThan(samples)
    expect(mission().safety.state).toBe('holding')
  })

  it('resumes the recording and returns to normal on release', () => {
    echo.send({ type: 'safety.stop', action: 'hold' })
    vi.advanceTimersByTime(ACK_DELAY_MS)
    expect(fixturePlayer.snapshot.status).toBe('paused')

    echo.send({ type: 'safety.release' })
    expect(fixturePlayer.snapshot.status).toBe('playing')
    vi.advanceTimersByTime(ACK_DELAY_MS)
    expect(mission().safety.state).toBe('normal')
  })

  it('starts and plays the recording that matches a typed instruction', () => {
    openNewMissionWithPreflightPassed()
    const result = echo.send({
      type: 'run.start',
      instruction: 'Go up 2 m, rotate right 90 degrees, then land.',
      strategy: 'llm_replan',
    })
    expect(result).toEqual({ accepted: true })
    expect(usePlayerStore.getState()).toMatchObject({ fixture: 'limit-conflict.rule-based', status: 'playing' })
  })

  it.skipIf(!PREFLIGHT_REQUIRED)('refuses to start a run while pre-flight is incomplete', () => {
    usePlayerStore.getState().unload()
    const result = echo.send({
      type: 'run.start',
      instruction: 'Go up 2 m, rotate right 90 degrees, then land.',
      strategy: 'llm_replan',
    })
    expect(result).toEqual({ accepted: false, reason: 'Pre-flight checks are not complete.' })
    expect(usePlayerStore.getState().fixture).toBeNull()
  })

  it('declines an instruction it has no recording for, and explains why', () => {
    openNewMissionWithPreflightPassed()
    const result = echo.send({ type: 'run.start', instruction: 'fly forward ten metres', strategy: 'llm_replan' })
    expect(result).toMatchObject({ accepted: false })
    expect(usePlayerStore.getState().fixture).toBeNull()
  })

  it('declines steering messages, because the run is a recording', () => {
    expect(echo.send({ type: 'user.message', text: 'go higher' })).toMatchObject({ accepted: false })
  })

  it('ignores requests it does not handle', () => {
    echo.send({ type: 'preflight.confirm', check: 'area_clear' })
    vi.advanceTimersByTime(ACK_DELAY_MS * 2)
    expect(mission().safety.state).toBe('normal')
    expect(fixturePlayer.snapshot.status).toBe('playing')
  })
})
