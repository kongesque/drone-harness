import { LoaderCircle } from 'lucide-react'
import { SAFETY_STATE_LABEL, STOP_SOURCE_LABEL, landingFailed } from '@/lib/safety'
import { cn } from '@/lib/utils'
import { useMissionStore } from '@/store/mission'
import { useSafetyStore, type StopAction } from '@/store/safety'

const PENDING_LABEL: Record<StopAction, string> = {
  hold: 'Hover requested',
  land: 'Land requested',
  kill: 'Emergency stop requested',
}

/**
 * What the safety layer is doing, in the top bar. It is quiet in normal flight and speaks up only
 * when something has been asked of the drone: a request waiting for an answer, a hold, a landing,
 * emergency stop, or a request that timed out. A state is a tinted pill, so it is seen without being
 * looked for; the emergency stop is solid red.
 * The controls themselves are slash commands in the message box and Esc.
 */
export function SafetyStatus() {
  const state = useMissionStore((store) => store.mission.safety.state)
  const source = useMissionStore((store) => store.mission.safety.source)
  const pending = useSafetyStore((store) => store.pending)
  const noResponse = useSafetyStore((store) => store.noResponse)
  const error = useSafetyStore((store) => store.error)
  const failed = landingFailed(state, source)
  // Too long to share a phone's top bar with the mission's name (TopNav hides the name).
  const wide = Boolean(error) || noResponse || pending === 'kill' || state === 'killed'

  return (
    <div className="flex min-w-0 items-center gap-3 text-sm" role="group" aria-label="Safety status" data-wide={wide || undefined}>
      {error ? (
        <span role="alert" className="text-warn max-sm:text-xs">{error}</span>
      ) : noResponse ? (
        <span role="alert" className="text-warn max-sm:text-xs">
          No response from the flight server.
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
        <span
          className={cn(
            'flex h-8 items-center gap-2 rounded-full px-3 whitespace-nowrap',
            state === 'killed' ? 'bg-danger-fill text-white' : 'bg-warn/15 text-foreground',
          )}
          role="status"
        >
          <span className={cn('size-2 shrink-0 rounded-full', state === 'killed' ? 'bg-white' : 'bg-warn')} aria-hidden />
          <span className="font-medium">{failed ? 'Landing failed' : SAFETY_STATE_LABEL[state]}</span>
          {!failed && source && STOP_SOURCE_LABEL[source] && <span className="hidden min-[1400px]:inline">by the {STOP_SOURCE_LABEL[source]}</span>}
        </span>
      )}
    </div>
  )
}
