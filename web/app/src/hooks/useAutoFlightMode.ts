import { useEffect, useRef } from 'react'
import { fetchDroneNearby } from '@/sources/drone'
import { useDroneSwitchStore } from '@/store/droneSwitch'
import { useLayoutStore } from '@/store/layout'
import { useHasMission, useLiveStore } from '@/store/live'
import { useMissionStore } from '@/store/mission'

const POLL_MS = 3000

/**
 * Moves the Drone | Simulator switch to Drone when the drone's Wi-Fi is joined while the simulator
 * flies. It never moves to Simulator by itself: a drone that goes quiet stays chosen and
 * useKeepConnecting keeps trying. The server still checks before it moves: it refuses while a run
 * is going or the drone is airborne. A mission on screen is left alone, as in useKeepConnecting,
 * since a switch would take it away. Choosing Simulator by hand while the drone is there is
 * respected: it moves to Drone again only after the drone has gone away and come back. Moving to
 * the drone only connects: a plan still waits for Approve plan.
 */
export function useAutoFlightMode(): void {
  const flying = useMissionStore((state) => state.mission.session?.mode)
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
