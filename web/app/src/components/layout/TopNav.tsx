import { List } from 'lucide-react'
import { Chip } from '@/components/run/Chip'
import { SafetyStatus } from '@/components/safety/SafetyStatus'
import { shortcutLabel } from '@/lib/shortcuts'
import { cn } from '@/lib/utils'
import { useRail } from '@/hooks/useRail'
import { useLayoutStore } from '@/store/layout'
import { useLiveStore } from '@/store/live'
import { DroneStatus } from './DroneStatus'
import { IconButton } from './IconButton'
import { MissionTitle } from './MissionTitle'

/**
 * Only when the live connection to the flight server is lost: stop requests cannot get through
 * then, so it must be visible. Mode and source are otherwise not shown here (REAL mode has its
 * amber edge across the top of the window).
 */
function ConnectionWarning() {
  const live = useLiveStore((state) => state.active)
  const status = useLiveStore((state) => state.status)
  if (!live || status === 'open' || status === 'connecting') return null
  return <Chip tone="warn">{status === 'closed' ? 'Disconnected' : 'Reconnecting'}</Chip>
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
        <ConnectionWarning />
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
