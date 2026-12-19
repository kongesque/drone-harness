import { useEffect, useRef } from 'react'
import { fetchDroneNearby } from '@/sources/drone'
import { useDroneSwitchStore } from '@/store/droneSwitch'
import { useLayoutStore } from '@/store/layout'
import { useHasMission, useLiveStore } from '@/store/live'
import { useMissionStore } from '@/store/mission'

const POLL_MS = 3000
/** A drone that has not answered for this long is gone, not just slow. */
const GONE_MS = 8000

/**
 * The Drone | Simulator switch follows the drone. With no drone it sits on Simulator; when the
 * drone's Wi-Fi is joined it moves to Drone, and back to Simulator when the drone goes quiet.
 * The server still checks before it moves: it refuses while a run is going or the drone is
 * airborne. A mission on screen is left alone, as in useKeepConnecting, since a switch would
 * take it away. Choosing Simulator by hand while the drone is there is respected: it moves to
 * Drone again only after the drone has gone away and come back. Moving to the drone only
 * connects: a plan still waits for Approve and fly.
 */
export function useAutoFlightMode(): void {
  const flying = useMissionStore((state) => state.mission.session?.mode)
  const linkDown = useMissionStore((state) => state.mission.links.pi_drone?.state === 'down')
  const following = useLiveStore((state) => state.active && state.status === 'open')
  const settingsOpen = useLayoutStore((state) => state.settingsOpen)
  const hasMission = useHasMission()
  const move = useDroneSwitchStore((state) => state.move)

  const free = following && (settingsOpen || !hasMission)
  // The poll below runs for as long as the server answers, so it reads the latest of these.
  const latest = useRef({ flying, free })
  useEffect(() => {
    latest.current = { flying, free }
  })

  // The drone went quiet on the real side: fall back to the simulator.
  useEffect(() => {
    if (!free || flying !== 'real' || !linkDown) return
    const timer = setTimeout(() => {
      useDroneSwitchStore.setState({ armed: false }) // until the drone has gone away and come back
      void move('sim')
    }, GONE_MS)
    return () => clearTimeout(timer)
  }, [free, flying, linkDown, move])

  // The drone's Wi-Fi shows up while the simulator flies: move to the drone.
  useEffect(() => {
    if (!following) return
    let cancelled = false
    let timer: ReturnType<typeof setTimeout>
    const poll = async () => {
      const nearby = await fetchDroneNearby()
      if (cancelled) return
      if (nearby === false) useDroneSwitchStore.setState({ armed: true })
      else if (nearby && useDroneSwitchStore.getState().armed) {
        const { flying: side, free: canMove } = latest.current
        if (side === 'sim' && canMove && (await move('real'))) useDroneSwitchStore.setState({ armed: false })
      }
      if (!cancelled) timer = setTimeout(() => void poll(), POLL_MS)
    }
    void poll()
    return () => {
      cancelled = true
      clearTimeout(timer)
    }
  }, [following, move])
}
