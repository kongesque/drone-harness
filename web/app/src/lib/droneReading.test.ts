import { describe, expect, it } from 'vitest'
import { droneGroups } from './droneReading.ts'

const value = (groups: ReturnType<typeof droneGroups>, label: string) =>
  groups.flatMap((group) => group.rows).find((row) => row.label === label)

describe('droneGroups', () => {
  it('shows the packet in readable units', () => {
    const groups = droneGroups({
      source: 'tt',
      fresh: true,
      state: { bat: 76, h: 80, tof: 78, baro: 12.5, templ: 60, temph: 63, time: 9, pitch: 1, roll: -2, yaw: 90,
        vgx: 5, vgy: 0, vgz: -1, agx: 3.4, agy: -0.6, agz: -999 },
    })
    expect(groups.flatMap((group) => group.rows.map((row) => row.value))).toEqual([
      'RoboMaster TT', 'Receiving', '76%', '80 cm', '78 cm', '12.50 m', '60–63 °C', '9 s',
      '1°, -2°, 90°', '50, 0, -10 cm/s', '3, -1, -999 cm/s²',
    ])
    expect(groups[0].note).toBeUndefined()
  })

  it('shows dashes, not old numbers, when nothing is arriving', () => {
    const groups = droneGroups({ source: 'tt', fresh: false, state: {} })
    expect(value(groups, 'Telemetry')).toMatchObject({ value: 'Not connected', warn: true })
    expect(value(groups, 'Battery')?.value).toBe('—')
  })

  it('says so when there is no flight server, and marks simulated values', () => {
    expect(value(droneGroups(null), 'Telemetry')).toMatchObject({ value: 'No flight server', warn: true })
    expect(value(droneGroups(undefined), 'Telemetry')).toMatchObject({ value: '—' })
    expect(droneGroups({ source: 'sim', fresh: true, state: {} })[0].note).toContain('Simulated')
  })
})
