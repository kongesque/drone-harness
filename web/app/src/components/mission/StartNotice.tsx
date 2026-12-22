import { SafetyStatus } from '@/components/safety/SafetyStatus'
import { Button } from '@/components/ui/button'
import { useDroneStatus } from '@/hooks/useDroneStatus'
import { landingFailed } from '@/lib/safety'
import { activeRun, isAirborne } from '@/lib/status'
import { cn } from '@/lib/utils'
import { useDroneSwitchStore } from '@/store/droneSwitch'
import { useLayoutStore } from '@/store/layout'
import { useMissionStore } from '@/store/mission'
import { goToEvaluation, goToChat } from '@/store/navigation'
import { useSafetyStore } from '@/store/safety'
import { TestDroneConnection } from './TestDroneConnection'

const NOT_CONNECTED = 'Drone not connected. Turn it on and join its Wi-Fi.'

/**
 * The line under the New mission box. Choosing Drone says here whether the drone is there. The
 * page has no top bar, so a lost link, a stop that was asked for, and a drone that an earlier
 * mission is still flying or left in the air are said here too.
 */
export function StartNotice() {
  const wanted = useLayoutStore((state) => state.flightMode)
  const flying = useMissionStore((state) => state.mission.session?.mode)
  const problem = useDroneSwitchStore((state) => state.problem)
  const { tone, label, lost } = useDroneStatus()
  const linkDown = useMissionStore((state) => state.mission.links.pi_drone?.state === 'down')
  const safety = useMissionStore((state) => state.mission.safety.state)
  const failedLanding = useMissionStore((state) => landingFailed(state.mission.safety.state, state.mission.safety.source))
  const asked = useSafetyStore((store) => store.pending !== null || store.noResponse || store.error !== null)

  const evaluating = useMissionStore((state) => state.mission.session?.benchmark === true)
  const running = useMissionStore((state) => !state.mission.session?.benchmark && activeRun(state.mission) !== undefined)
  const runningChat = useMissionStore((state) => activeRun(state.mission)?.chatId)
  const airborne = useMissionStore((state) => !state.mission.session?.benchmark && isAirborne(state.mission))

  const real = wanted === 'real'
  const switched = flying === undefined || flying === wanted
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
      {stopped && <SafetyStatus />}
      {safety === 'holding' && <p>{failedLanding ? 'Type /land to try again.' : 'Type /resume to fly again.'}</p>}
      {evaluating && !lost && !stopped && (
        <div className="flex items-center gap-1">
          <p>An evaluation is running.</p>
          <Button variant="ghost" className="h-7 px-2 text-xs" onClick={() => goToEvaluation()}>
            Open
          </Button>
        </div>
      )}
      {running && !lost && !stopped && (
        <div className="flex items-center gap-1">
          <p>A mission is still running.</p>
          {runningChat && (
            <Button variant="ghost" className="h-7 px-2 text-xs" onClick={() => void goToChat(runningChat)}>
              Open
            </Button>
          )}
        </div>
      )}
      {airborne && !running && !trouble && !stopped && <p>The drone is in the air. Type /land to land it.</p>}
      {real && !trouble && !stopped && !evaluating && !running && !airborne && (
        <div className="flex items-center gap-1">
          <p>Real drone. Clear the area.</p>
          <TestDroneConnection />
        </div>
      )}
    </div>
  )
}
