import { LoaderCircle } from 'lucide-react'
import { SAFETY_STATE_LABEL, STOP_SOURCE_LABEL } from '@/lib/safety'
import { cn } from '@/lib/utils'
import { useMissionStore } from '@/store/mission'
import { useSafetyStore, type StopAction } from '@/store/safety'

const PENDING_LABEL: Record<StopAction, string> = {
  hold: 'Hover requested',
  land: 'Land requested',
  kill: 'Kill requested',
}

/**
 * What the safety layer is doing, in the top bar. It is quiet in normal flight and speaks up only
 * when something has been asked of the drone: a request waiting for an answer, a hold, a landing,
 * cut motors, or no answer at all (then the hardware stop button is the only thing that works).
 * The controls themselves are slash commands in the message box and Esc.
 */
export function SafetyStatus() {
  const state = useMissionStore((store) => store.mission.safety.state)
  const source = useMissionStore((store) => store.mission.safety.source)
  const pending = useSafetyStore((store) => store.pending)
  const noResponse = useSafetyStore((store) => store.noResponse)

  return (
    <div className="flex items-center gap-4" role="group" aria-label="Safety status">
      {noResponse ? (
        <span role="alert" className="text-warn">
          No response. Use the stop button.
        </span>
      ) : (
        pending && (
          <span role="status" className="flex items-center gap-1.5 text-text-secondary">
            <LoaderCircle className="size-3.5 motion-safe:animate-spin" aria-hidden />
            {PENDING_LABEL[pending]}
          </span>
        )
      )}

      {state !== 'normal' && (
        <span className="flex items-center gap-1.5" role="status">
          <span className={cn('size-1.5 rounded-full', state === 'killed' ? 'bg-danger' : 'bg-warn')} aria-hidden />
          <span className="font-medium">{SAFETY_STATE_LABEL[state]}</span>
          {source && <span className="hidden text-muted-foreground min-[1400px]:inline">{STOP_SOURCE_LABEL[source]}</span>}
        </span>
      )}
    </div>
  )
}
