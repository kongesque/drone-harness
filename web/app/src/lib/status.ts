import type { FlightState, MissionState, RunState } from '@/events'
import { SCENARIO_LABEL } from './labels.ts'

/** Display text and tone for the drone and the mission, derived from the mission state. */

export const FLIGHT_STATE_LABEL: Record<FlightState, string> = {
  landed: 'Landed',
  taking_off: 'Taking off',
  hovering: 'Hovering',
  moving: 'Moving',
  landing: 'Landing',
}

/** The mission pad under the drone. None between two pads is normal; a dash means there is no reading. */
export function missionPadValue(pad: number | null | undefined): string {
  return pad === undefined ? '—' : pad === null ? 'None' : `${pad}`
}

export type DroneTone = 'ok' | 'warn' | 'danger' | 'unknown'

export interface DroneStatus {
  tone: DroneTone
  label: string
}

/** The latest telemetry flight state across runs, if any. */
function latestFlightState(mission: MissionState): FlightState | undefined {
  for (let i = mission.runOrder.length - 1; i >= 0; i--) {
    const point = mission.runs[mission.runOrder[i]]?.telemetry.at(-1)
    if (point) return point.flightState
  }
  return undefined
}

/** The drone is in the air, as far as its telemetry says (it keeps coming after a run ends). */
export function isAirborne(mission: MissionState): boolean {
  const state = latestFlightState(mission)
  return state !== undefined && state !== 'landed'
}

/** The run that is not over yet, if any: planning, waiting for you, or flying. */
export function activeRun(mission: MissionState): RunState | undefined {
  const latest = mission.runOrder.at(-1)
  const run = latest ? mission.runs[latest] : undefined
  return run && run.phase !== 'finished' ? run : undefined
}

/** One-glance drone health: link first, then the safety state. What the drone is doing is in the live panel. */
export function droneStatus(mission: MissionState): DroneStatus {
  if (!mission.session) return { tone: 'unknown', label: 'No session' }

  const link = mission.links.pi_drone
  if (!link) return { tone: 'unknown', label: 'Waiting for the drone link' }
  if (link.state === 'down') return { tone: 'danger', label: 'Not connected' }

  switch (mission.safety.state) {
    case 'killed':
      return { tone: 'danger', label: 'Emergency stop sent' }
    case 'landing':
      return { tone: 'warn', label: 'Landing on request' }
    case 'holding':
      return { tone: 'warn', label: 'Holding position' }
    case 'normal':
      break
  }

  if (link.state === 'degraded') return { tone: 'warn', label: 'Link degraded' }

  return { tone: 'ok', label: 'Connected' }
}

/** The mission title: a friendly scenario name, else the instruction shortened, else a placeholder. */
/** The mission is named after its first run (the first one shown, in a live session). */
/**
 * The runs a mission view shows. `since` skips runs from before the last New mission. When runs
 * carry a saved chat id, only the latest chat's runs are shown: the server opens a new chat for
 * each mission, so earlier chats of the same server session stay out of the thread. A resumed
 * chat shows only the runs from its last `chat.resumed` on: the server re-sent its whole mission
 * there, so any copies of its runs from before would show twice.
 */
export function visibleRunIds(mission: MissionState, since = 0): string[] {
  if (mission.session?.benchmark) return []
  const latest = mission.runOrder.at(-1)
  const chatId = latest ? mission.runs[latest]?.chatId : undefined
  const from = Math.max(since, chatId === undefined ? 0 : (mission.resumedAt[chatId] ?? 0))
  const ids = from === 0 ? mission.runOrder : mission.runOrder.slice(from)
  return chatId === undefined ? ids : ids.filter((id) => mission.runs[id]?.chatId === chatId)
}

export function missionTitle(mission: MissionState, firstRunId: string | undefined = mission.runOrder[0]): string {
  const first = firstRunId ? mission.runs[firstRunId] : undefined
  if (!first) return 'New mission'
  const scenario = first.scenarioId ? SCENARIO_LABEL[first.scenarioId] : undefined
  if (scenario) return scenario
  const text = first.instruction.trim()
  return text.length > 36 ? `${text.slice(0, 35).trimEnd()}…` : text
}
