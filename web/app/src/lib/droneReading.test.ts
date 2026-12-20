import { describe, expect, it } from 'vitest'
import { droneConnection, droneGroups } from './droneReading.ts'

describe('droneGroups', () => {
  it('shows the packet in readable units', () => {
    const groups = droneGroups({
      source: 'tt',
      fresh: true,
      state: { bat: 76, h: 80, tof: 78, baro: 12.5, templ: 60, temph: 63, time: 9, pitch: 1, roll: -2, yaw: 90,
        vgx: 5, vgy: 0, vgz: -1, agx: 3.4, agy: -0.6, agz: -999 },
    })
    expect(groups.flatMap((group) => group.rows.map((row) => row.value))).toEqual([
      '76%', '80 cm', '78 cm', '12.50 m', '60–63 °C', '9 s', '1°, -2°, 90°', '50, 0, -10 cm/s', '3, -1, -999 cm/s²',
    ])
  })

  it('says when the ToF has no reading', () => {
    const rows = droneGroups({ source: 'tt', fresh: true, state: { tof: 6553 } })[0].rows
    expect(rows.find((row) => row.label === 'Distance to floor')?.value).toBe('No reading')
  })

  it('shows dashes for what the drone did not report', () => {
    expect(droneGroups({ source: 'tt', fresh: true, state: {} })[0].rows[0].value).toBe('—')
  })
})

describe('droneConnection', () => {
  const sim = { source: 'sim', fresh: true, state: {} } as const
  const drone = { source: 'tt', fresh: true, state: {} } as const

  it('shows readings only when the chosen side answers', () => {
    expect(droneConnection('sim', sim, false, null)).toMatchObject({ status: 'Running', live: true })
    expect(droneConnection('real', drone, false, null)).toMatchObject({ status: 'Connected', live: true })
    expect(droneConnection('real', sim, false, null)).toMatchObject({ status: 'Not connected', live: false })
    expect(droneConnection('real', { ...drone, fresh: false }, false, null)).toMatchObject({
      status: 'Not connected', warn: true, live: false,
    })
  })

  it('says it is connecting, then what to do', () => {
    expect(droneConnection('real', sim, true, null)).toMatchObject({ status: 'Connecting…' })
    expect(droneConnection('real', sim, false, 'Drone not connected. Turn it on and join its Wi-Fi.').note).toBe(
      'Turn the drone on and join its Wi-Fi.',
    )
    expect(droneConnection('sim', drone, false, 'Finish the mission and land before switching.')).toMatchObject({
      status: 'Still on the drone', note: 'Finish the mission and land before switching.',
    })
  })

  it('says so when there is no flight server', () => {
    expect(droneConnection('sim', null, false, null)).toMatchObject({ status: 'No flight server', live: false })
    expect(droneConnection('sim', undefined, false, null)).toMatchObject({ status: '—', live: false })
  })
})
