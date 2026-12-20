import type { DroneReading, DroneStateField, Mode } from '../events/types.ts'

export interface ReadingGroup {
  label: string
  rows: { label: string; value: string }[]
}

export interface DroneConnection {
  status: string
  warn?: boolean
  /** What to do about it, or what the readings are. */
  note?: string
  /** The chosen side is answering, so its readings are worth showing. */
  live: boolean
}

const NONE = '—'
/** The downward ToF sends 6553 cm when it has no reading; nothing above this is a distance. */
const TOF_MAX_CM = 1000
const HINT = 'Turn the drone on and join its Wi-Fi.'

/**
 * The top of the Drone settings page: whether the side chosen with the switch is there. `reading`
 * is undefined before the first answer and null when the flight server does not answer.
 */
export function droneConnection(
  wanted: Mode,
  reading: DroneReading | null | undefined,
  connecting: boolean,
  problem: string | null,
): DroneConnection {
  if (reading === undefined) return { status: NONE, live: false }
  if (reading === null) return { status: 'No flight server', warn: true, live: false }
  const flying: Mode = reading.source === 'sim' ? 'sim' : 'real'
  if (wanted !== flying) {
    if (connecting && !problem) return { status: wanted === 'real' ? 'Connecting…' : 'Switching…', live: false }
    const why = problem && !problem.startsWith('Drone not connected') ? problem : undefined
    return wanted === 'real'
      ? { status: 'Not connected', warn: true, note: why ?? HINT, live: false }
      : { status: 'Still on the drone', warn: true, note: why, live: false }
  }
  if (!reading.fresh) return { status: 'Not connected', warn: true, note: flying === 'real' ? HINT : undefined, live: false }
  return flying === 'real'
    ? { status: 'Connected', live: true }
    : { status: 'Running', note: 'The readings below are simulated.', live: true }
}

/** The Drone settings page's readings. A value the drone did not report shows as a dash. */
export function droneGroups(reading: DroneReading): ReadingGroup[] {
  const { state } = reading
  const values = (format: (numbers: number[]) => string, ...fields: DroneStateField[]) => {
    const numbers = fields.map((field) => state[field])
    return numbers.every((number) => number !== undefined) ? format(numbers) : NONE
  }
  const whole = (numbers: number[], scale = 1) => numbers.map((number) => Math.round(number * scale))

  return [
    {
      label: 'Readings',
      rows: [
        { label: 'Battery', value: values(([bat]) => `${bat}%`, 'bat') },
        { label: 'Height above takeoff', value: values(([h]) => `${h} cm`, 'h') },
        {
          label: 'Distance to floor',
          value: values(([tof]) => (tof > 0 && tof <= TOF_MAX_CM ? `${tof} cm` : 'No reading'), 'tof'),
        },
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
