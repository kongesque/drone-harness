import { List } from 'lucide-react'
import { Chip } from '@/components/run/Chip'
import { SafetyStatus } from '@/components/safety/SafetyStatus'
import { shortcutLabel } from '@/lib/shortcuts'
import { cn } from '@/lib/utils'
import { useRail } from '@/hooks/useRail'
import { useLayoutStore } from '@/store/layout'
import { useLiveStore } from '@/store/live'
import { useMissionStore } from '@/store/mission'
import { DroneStatus } from './DroneStatus'
import { IconButton } from './IconButton'
import { MissionTitle } from './MissionTitle'

function ModeBadge() {
  const mode = useMissionStore((state) => state.mission.session?.mode)
  if (!mode) return null
  // REAL is amber so the two modes can never be mistaken for each other.
  return <Chip tone={mode === 'real' ? 'warn' : 'neutral'}>{mode.toUpperCase()}</Chip>
}

/** Live from the flight server, or a replay. A lost connection says so, since stop requests cannot get through. */
function SourceBadge() {
  const live = useLiveStore((state) => state.active)
  const status = useLiveStore((state) => state.status)
  if (!live) return <Chip tone="neutral">REPLAY</Chip>
  if (status === 'open') return <Chip tone="neutral">LIVE</Chip>
  return <Chip tone="warn">{status === 'closed' ? 'DISCONNECTED' : 'RECONNECTING'}</Chip>
}

/**
 * Left: sidebar toggle, mission title, drone status. Right: the safety status (quiet unless the
 * drone has been asked to hold, land, or stop) and the live session panel toggle. The safety
 * controls themselves are slash commands in the message box, plus Esc.
 */
export function TopNav() {
  const rail = useRail()
  const rightOpen = useLayoutStore((state) => state.rightOpen)
  const toggleRight = useLayoutStore((state) => state.toggleRight)

  return (
    <header className="flex h-12 shrink-0 items-center justify-between gap-3 border-b-[0.5px] border-border px-3">
      {/* With the sidebar shut the bar reaches the left edge, so it leaves room for the sidebar
          toggle, which the app shell keeps in that corner. */}
      <div
        className={cn(
          'flex min-w-0 items-center gap-1',
          rail.open && !rail.overlay ? 'pl-0' : 'pl-10',
        )}
      >
        <MissionTitle />
        <DroneStatus />
        <ModeBadge />
        <SourceBadge />
      </div>

      <div className="flex shrink-0 items-center gap-2">
        <SafetyStatus />
        <IconButton
          label={rightOpen ? 'Hide live session panel' : 'Show live session panel'}
          shortcut={shortcutLabel('B', { alt: true })}
          pressed={rightOpen}
          onClick={toggleRight}
          className="ml-1"
        >
          <List />
        </IconButton>
      </div>
    </header>
  )
}
