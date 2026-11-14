import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { isPreflightReady } from '@/events'
import { preflightRows, summarizePreflight } from '@/lib/preflight'
import { useMissionStore } from '@/store/mission'
import { ACK_DELAY_MS, createReplayEcho } from './replayEcho.ts'
import { PREFLIGHT_STEP_MS, startReplayPreflight } from './replayPreflight.ts'

const mission = () => useMissionStore.getState().mission
const summary = () => summarizePreflight(preflightRows(mission().preflight))
const echo = createReplayEcho()

describe('replay pre-flight', () => {
  let stop: () => void

  beforeEach(() => {
    vi.useFakeTimers()
    useMissionStore.getState().replace([])
    stop = startReplayPreflight()
  })

  afterEach(() => {
    stop()
    vi.useRealTimers()
  })

  it('opens a simulated session with every check pending', () => {
    expect(mission().session?.mode).toBe('sim')
    expect(Object.values(mission().preflight).every((check) => check.state === 'pending')).toBe(true)
    expect(summary()).toMatchObject({ passed: 0, ready: false, canConfirm: false })
  })

  it('passes the automatic checks one at a time', () => {
    vi.advanceTimersByTime(PREFLIGHT_STEP_MS * 3)
    expect(summary().passed).toBe(3)
    expect(mission().preflight.ui_pi_link?.state).toBe('pass')
    expect(mission().preflight.telemetry_fresh?.state).toBe('pending')
  })

  it('waits for a person to confirm the area, then is ready', () => {
    vi.advanceTimersByTime(PREFLIGHT_STEP_MS * 7)
    expect(summary()).toMatchObject({ passed: 7, ready: false, canConfirm: true })
    expect(isPreflightReady(mission())).toBe(false)

    expect(echo.send({ type: 'preflight.confirm', check: 'area_clear' })).toEqual({ accepted: true })
    vi.advanceTimersByTime(ACK_DELAY_MS)
    expect(isPreflightReady(mission())).toBe(true)
  })

  it('refuses to confirm the area before the automatic checks have passed', () => {
    vi.advanceTimersByTime(PREFLIGHT_STEP_MS * 2)
    expect(echo.send({ type: 'preflight.confirm', check: 'area_clear' })).toMatchObject({ accepted: false })
    vi.advanceTimersByTime(ACK_DELAY_MS)
    expect(mission().preflight.area_clear?.state).toBe('pending')
  })

  it('stops reporting when cancelled', () => {
    vi.advanceTimersByTime(PREFLIGHT_STEP_MS * 2)
    stop()
    vi.advanceTimersByTime(PREFLIGHT_STEP_MS * 10)
    expect(summary().passed).toBe(2)
  })
})
