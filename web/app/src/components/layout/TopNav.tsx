import { List } from 'lucide-react'
import { SafetyStatus } from '@/components/safety/SafetyStatus'
import { shortcutLabel } from '@/lib/shortcuts'
import { cn } from '@/lib/utils'
import { useRail } from '@/hooks/useRail'
import { useChatsStore } from '@/store/chats'
import { useLayoutStore } from '@/store/layout'
import { DroneStatus } from './DroneStatus'
import { IconButton } from './IconButton'
import { MissionTitle } from './MissionTitle'

/**
 * Left: sidebar toggle, mission title, drone status. Right: the safety status (quiet unless the
 * drone has been asked to hold, land, or stop) and the live session panel toggle. The safety
 * controls themselves are slash commands in the message box, plus Esc.
 */
export function TopNav() {
  const rail = useRail()
  const rightOpen = useLayoutStore((state) => state.rightOpen)
  const toggleRight = useLayoutStore((state) => state.toggleRight)
  // On a refresh the bar is drawn before the mission list has answered. Until the mission's name
  // is known the title and drone status stay hidden (their space kept), then appear in place,
  // rather than showing an empty title and a drone icon that jumps right when the name arrives.
  const nameKnown = useChatsStore(
    (state) => state.opening === null || state.chats.some((chat) => chat.id === state.opening) || state.loaded,
  )

  return (
    <header className="flex min-h-12 shrink-0 flex-wrap items-center gap-x-2 border-b-[0.5px] border-border px-3 py-1.5 sm:flex-nowrap sm:gap-x-3">
      {/* With the sidebar shut the bar reaches the left edge, so it leaves room for the sidebar
          toggle, which the app shell keeps in that corner. */}
      <div
        className={cn(
          'group/nav flex min-w-0 flex-1 items-center gap-1',
          rail.open && !rail.overlay ? 'pl-0' : 'pl-10',
          !nameKnown && 'invisible',
        )}
      >
        <MissionTitle />
        {/* Out of the way while the name is being edited, so the field has the bar to itself. */}
        <span className="contents group-has-[[data-renaming]]/nav:hidden">
          <DroneStatus />
        </span>
      </div>

      <div className="contents sm:flex sm:min-w-0 sm:items-center sm:gap-2">
        <SafetyStatus />
        <IconButton
          label={rightOpen ? 'Hide live session panel' : 'Show live session panel'}
          shortcut={shortcutLabel('B', { alt: true })}
          pressed={rightOpen}
          onClick={toggleRight}
          className="sm:ml-1"
        >
          <List />
        </IconButton>
      </div>
    </header>
  )
}
