import { useState } from 'react'
import { activeRun } from '@/lib/status'
import { useLayoutStore } from '@/store/layout'
import { useMissionStore, type MissionStore } from '@/store/mission'

/** What a refusal can be about: the switch, the connection, a stop, and whether a run is going. */
const situation = ({ mission }: MissionStore, wanted: string) =>
  [
    wanted,
    mission.session?.mode,
    mission.session?.benchmark,
    mission.links.pi_drone?.state,
    mission.safety.state,
    activeRun(mission)?.id,
  ].join()

/**
 * Why the last request was declined. It goes away once what it was about has changed (the drone
 * connected, say, or the run ended), so it never contradicts what the page says now.
 */
export function useReason() {
  const [declined, setDeclined] = useState<{ reason: string; when: string } | null>(null)
  const wanted = useLayoutStore((state) => state.flightMode)
  const now = useMissionStore((state) => situation(state, wanted))
  const setReason = (reason: string | null) =>
    setDeclined(
      reason === null
        ? null
        : // Read here, not from the last render: the answer to a request comes later.
          { reason, when: situation(useMissionStore.getState(), useLayoutStore.getState().flightMode) },
    )
  return [declined?.when === now ? declined.reason : null, setReason] as const
}
