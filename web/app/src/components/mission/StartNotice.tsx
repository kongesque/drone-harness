import type { ReactNode } from 'react'
import { SafetyStatus } from '@/components/safety/SafetyStatus'
import { useDroneStatus } from '@/hooks/useDroneStatus'
import { cn } from '@/lib/utils'
import { useMissionStore } from '@/store/mission'
import { useSafetyStore } from '@/store/safety'

/**
 * The line under the New mission box. That page has no top bar, so a problem with the link or a
 * stop that was asked for is said here. With nothing to report it shows its children.
 */
export function StartNotice({ children }: { children?: ReactNode }) {
  const { tone, label, lost } = useDroneStatus()
  const linkDown = useMissionStore((state) => state.mission.links.pi_drone?.state === 'down')
  const safety = useMissionStore((state) => state.mission.safety.state)
  const asked = useSafetyStore((store) => store.pending !== null || store.noResponse || store.error !== null)
  // While a stop is in force the drone's status only repeats it, unless the link is the news.
  const troubled = (tone === 'warn' || tone === 'danger') && (lost || linkDown || safety === 'normal')
  const stopped = asked || safety !== 'normal'

  if (!troubled && !stopped) return <p aria-live="polite">{children}</p>
  return (
    <div className="flex flex-wrap items-center justify-center gap-x-3 gap-y-1">
      {troubled && (
        <p role="status" className="flex items-center gap-1.5">
          <span className={cn('size-1.5 rounded-full', tone === 'danger' ? 'bg-danger' : 'bg-warn')} aria-hidden />
          {label}
        </p>
      )}
      {stopped && <SafetyStatus showSource={false} />}
      {safety === 'holding' && <p>Type /resume to fly again.</p>}
    </div>
  )
}
