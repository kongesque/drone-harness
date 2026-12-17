import { droneStatus, type DroneStatus } from '@/lib/status'
import { useLiveStore } from '@/store/live'
import { useMissionStore } from '@/store/mission'

/**
 * The drone's status now. A lost link to the flight server (`lost`) outranks what the server last
 * reported: stop requests cannot get through.
 */
export function useDroneStatus(): DroneStatus & { lost: boolean } {
  // Read one value at a time: an object built in a selector would be new on every check.
  const tone = useMissionStore((state) => droneStatus(state.mission).tone)
  const label = useMissionStore((state) => droneStatus(state.mission).label)
  const live = useLiveStore((state) => state.active)
  const link = useLiveStore((state) => state.status)
  const lost = live && (link === 'reconnecting' || link === 'closed')
  if (!lost) return { tone, label, lost }
  return {
    tone: 'danger',
    label: link === 'closed' ? 'Disconnected from the flight server' : 'Reconnecting to the flight server',
    lost,
  }
}
