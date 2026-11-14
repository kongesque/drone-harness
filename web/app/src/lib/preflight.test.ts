import { describe, expect, it } from 'vitest'
import { preflightRows, summarizePreflight } from './preflight.ts'

const ALL_PASS = {
  ui_pi_link: { state: 'pass' as const },
  pi_drone_link: { state: 'pass' as const },
  llm_reachable: { state: 'pass' as const },
  telemetry_fresh: { state: 'pass' as const },
  battery: { state: 'pass' as const },
  geofence: { state: 'pass' as const },
  stop_button: { state: 'pass' as const },
  area_clear: { state: 'pass' as const },
}

describe('preflightRows', () => {
  it('lists every required check in order, "waiting" until the backend reports', () => {
    const rows = preflightRows({})
    expect(rows).toHaveLength(8)
    expect(rows.map((row) => row.id)).toEqual([
      'ui_pi_link',
      'pi_drone_link',
      'llm_reachable',
      'telemetry_fresh',
      'battery',
      'geofence',
      'stop_button',
      'area_clear',
    ])
    expect(rows.every((row) => row.state === 'waiting')).toBe(true)
  })

  it('carries state and detail through, and marks only the area check as human', () => {
    const rows = preflightRows({ battery: { state: 'fail', detail: 'Battery 12%, minimum 20%' } })
    const battery = rows.find((row) => row.id === 'battery')
    expect(battery).toMatchObject({ state: 'fail', detail: 'Battery 12%, minimum 20%', human: false })
    expect(rows.filter((row) => row.human).map((row) => row.id)).toEqual(['area_clear'])
  })
})

describe('summarizePreflight', () => {
  it('counts passes and failures', () => {
    const summary = summarizePreflight(
      preflightRows({ ui_pi_link: { state: 'pass' }, battery: { state: 'fail' }, geofence: { state: 'pending' } }),
    )
    expect(summary).toMatchObject({ passed: 1, failed: 1, total: 8, ready: false })
  })

  it('is ready only when all eight pass', () => {
    expect(summarizePreflight(preflightRows(ALL_PASS)).ready).toBe(true)
    expect(summarizePreflight(preflightRows({ ...ALL_PASS, stop_button: { state: 'pending' } })).ready).toBe(false)
  })

  it('lets the person confirm the area only after every automatic check has passed', () => {
    const { area_clear: _area, ...automatic } = ALL_PASS
    expect(summarizePreflight(preflightRows(automatic)).canConfirm).toBe(true)
    expect(summarizePreflight(preflightRows({ ...automatic, battery: { state: 'pending' } })).canConfirm).toBe(false)
    expect(summarizePreflight(preflightRows({ ...automatic, battery: { state: 'fail' } })).canConfirm).toBe(false)
  })

  it('has nothing left to confirm once the area is confirmed', () => {
    expect(summarizePreflight(preflightRows(ALL_PASS)).canConfirm).toBe(false)
  })
})
