import { useEffect } from 'react'
import { SafetyStatus } from '@/components/safety/SafetyStatus'
import { useDroneStatus } from '@/hooks/useDroneStatus'
import { cn } from '@/lib/utils'
import { useDroneSwitchStore } from '@/store/droneSwitch'
import { useLayoutStore } from '@/store/layout'
import { useLiveStore } from '@/store/live'
import { useMissionStore } from '@/store/mission'
import { useSafetyStore } from '@/store/safety'
import { TestDroneConnection } from './TestDroneConnection'

const RETRY_MS = 3000
const NOT_CONNECTED = 'Drone not connected. Turn it on and join its Wi-Fi.'

/**
 * The line under the New mission box. Choosing Drone says here whether the drone is there. The
 * page has no top bar, so a lost link or a stop that was asked for is said here too.
 */
export function StartNotice() {
  const wanted = useLayoutStore((state) => state.flightMode)
  const flying = useMissionStore((state) => state.mission.session?.mode)
  const live = useLiveStore((state) => state.active)
  const connecting = useDroneSwitchStore((state) => state.connecting)
  const problem = useDroneSwitchStore((state) => state.problem)
  const apply = useDroneSwitchStore((state) => state.apply)
  const { tone, label, lost } = useDroneStatus()
  const linkDown = useMissionStore((state) => state.mission.links.pi_drone?.state === 'down')
  const safety = useMissionStore((state) => state.mission.safety.state)
  const asked = useSafetyStore((store) => store.pending !== null || store.noResponse || store.error !== null)

  const real = wanted === 'real'
  const switched = flying === undefined || flying === wanted
  // While Drone is chosen and the drone is not answering, keep trying: joining its Wi-Fi is enough.
  const missing = live && !lost && real && flying !== undefined && (!switched || linkDown)
  useEffect(() => {
    if (!missing || connecting) return
    const timer = setTimeout(() => void apply(), RETRY_MS)
    return () => clearTimeout(timer)
  }, [missing, connecting, apply])

  const stopped = asked || safety !== 'normal'
  let trouble: { text: string; dot: string } | null = null
  if (lost) trouble = { text: label, dot: 'bg-danger' }
  else if (!switched) {
    trouble = problem
      ? { text: problem, dot: 'bg-danger' }
      : { text: real ? 'Connecting to the drone…' : 'Switching…', dot: 'bg-neutral-500' }
  } else if (real && linkDown) trouble = { text: NOT_CONNECTED, dot: 'bg-danger' }
  else if (tone === 'warn' && safety === 'normal') trouble = { text: label, dot: 'bg-warn' }

  return (
    <div className="flex flex-wrap items-center justify-center gap-x-3 gap-y-1">
      {trouble && (
        <p role="status" className="flex items-center gap-1.5">
          <span className={cn('size-1.5 shrink-0 rounded-full', trouble.dot)} aria-hidden />
          {trouble.text}
        </p>
      )}
      {stopped && <SafetyStatus showSource={false} />}
      {safety === 'holding' && <p>Type /start to fly again.</p>}
      {real && !trouble && !stopped && (
        <div className="flex items-center gap-1">
          <p>Real drone. Clear the area.</p>
          <TestDroneConnection />
        </div>
      )}
    </div>
  )
}
