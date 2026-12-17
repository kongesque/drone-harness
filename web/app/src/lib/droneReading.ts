import type { DroneReading, DroneStateField } from '../events/types.ts'

export interface ReadingGroup {
  label: string
  note?: string
  rows: { label: string; value: string; warn?: boolean }[]
}

const NONE = '—'

/**
 * The Drone settings page's rows. `reading` is undefined before the first answer and null when
 * the flight server does not answer. A value the drone did not report shows as a dash.
 */
export function droneGroups(reading: DroneReading | null | undefined): ReadingGroup[] {
  const state = reading?.state ?? {}
  const values = (format: (numbers: number[]) => string, ...fields: DroneStateField[]) => {
    const numbers = fields.map((field) => state[field])
    return numbers.every((number) => number !== undefined) ? format(numbers) : NONE
  }
  const whole = (numbers: number[], scale = 1) => numbers.map((number) => Math.round(number * scale))

  const link =
    reading === undefined ? NONE : reading === null ? 'No flight server' : reading.fresh ? 'Receiving' : 'No data'

  return [
    {
      label: 'Connection',
      note:
        reading?.source === 'sim'
          ? 'Simulated values. To read a real TT, start the flight server with --drone.'
          : undefined,
      rows: [
        { label: 'Drone', value: reading ? (reading.source === 'sim' ? 'Simulator' : 'RoboMaster TT') : NONE },
        { label: 'Telemetry', value: link, warn: reading === null || reading?.fresh === false },
      ],
    },
    {
      label: 'Readings',
      rows: [
        { label: 'Battery', value: values(([bat]) => `${bat}%`, 'bat') },
        { label: 'Height above takeoff', value: values(([h]) => `${h} cm`, 'h') },
        { label: 'Distance below (ToF)', value: values(([tof]) => `${tof} cm`, 'tof') },
        { label: 'Barometer', value: values(([baro]) => `${baro.toFixed(2)} m`, 'baro') },
        { label: 'Temperature', value: values(([low, high]) => `${low}–${high} °C`, 'templ', 'temph') },
        { label: 'Motor time', value: values(([time]) => `${time} s`, 'time') },
      ],
    },
    {
      label: 'Motion',
      rows: [
        {
          label: 'Pitch, roll, yaw',
          value: values((n) => whole(n).map((degrees) => `${degrees}°`).join(', '), 'pitch', 'roll', 'yaw'),
        },
        // The packet gives speed in dm/s; the rest of the app speaks cm/s.
        { label: 'Speed (x, y, z)', value: values((n) => `${whole(n, 10).join(', ')} cm/s`, 'vgx', 'vgy', 'vgz') },
        { label: 'Acceleration (x, y, z)', value: values((n) => `${whole(n).join(', ')} cm/s²`, 'agx', 'agy', 'agz') },
      ],
    },
  ]
}
