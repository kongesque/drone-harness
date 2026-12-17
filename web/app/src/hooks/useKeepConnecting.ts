import { useEffect } from 'react'
import { useDroneSwitchStore } from '@/store/droneSwitch'
import { useLayoutStore } from '@/store/layout'
import { useHasMission, useLiveStore } from '@/store/live'
import { useMissionStore } from '@/store/mission'

const RETRY_MS = 3000

/**
 * While the server is not flying the side that was chosen, or the drone is not answering, keeps
 * trying: joining its Wi-Fi, or landing, is enough. A mission on screen is left alone, since
 * switching would take it away.
 */
export function useKeepConnecting(): void {
  const wanted = useLayoutStore((state) => state.flightMode)
  const settingsOpen = useLayoutStore((state) => state.settingsOpen)
  const flying = useMissionStore((state) => state.mission.session?.mode)
  const linkDown = useMissionStore((state) => state.mission.links.pi_drone?.state === 'down')
  const following = useLiveStore((state) => state.active && state.status === 'open')
  const hasMission = useHasMission()
  const connecting = useDroneSwitchStore((state) => state.connecting)
  const apply = useDroneSwitchStore((state) => state.apply)

  const missing =
    following && flying !== undefined &&
    (flying === wanted ? wanted === 'real' && linkDown : settingsOpen || !hasMission)

  useEffect(() => {
    if (!missing || connecting) return
    const timer = setTimeout(() => void apply(), RETRY_MS)
    return () => clearTimeout(timer)
  }, [missing, connecting, apply])
}
