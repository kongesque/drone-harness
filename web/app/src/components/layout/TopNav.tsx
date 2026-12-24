import { PanelRight } from 'lucide-react'
import { SafetyStatus } from '@/components/safety/SafetyStatus'
import { shortcutLabel } from '@/lib/shortcuts'
import { cn } from '@/lib/utils'
import { useRail } from '@/hooks/useRail'
import { useChatsStore } from '@/store/chats'
import { useLayoutStore } from '@/store/layout'
import { useLiveStore } from '@/store/live'
import { useMissionStore } from '@/store/mission'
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
  // The drone status needs the mode too, or it shows a grey dot and no name, then changes a moment
  // later. With no flight server there is nothing to wait for.
  const hasSession = useMissionStore((state) => state.mission.session !== null)
  const noServer = useLiveStore((state) => state.available === false)
  const ready = nameKnown && (hasSession || noServer)

  return (
    // On a wide screen the panel's icon ends where the panel's content does, 16 px from the edge.
    <header className="group/bar flex h-12 shrink-0 items-center justify-between gap-3 border-b-[0.5px] border-border px-3.5 sm:pr-1.5">
      {/* With the sidebar shut the bar reaches the left edge, so it leaves room for the sidebar
          toggle, which the app shell keeps in that corner. */}
      <div
        className={cn(
          'group/nav flex min-w-0 items-center gap-1',
          rail.open && !rail.overlay ? 'pl-0' : 'pl-10',
          !ready && 'invisible',
        )}
      >
        {/* On a phone a long safety message needs the bar more than the name does, unless the name is
            being edited. */}
        <span className="contents max-sm:group-has-[[data-wide]]/bar:not-has-[[data-renaming]]:hidden">
          <MissionTitle />
        </span>
        {/* Out of the way while the name is being edited, so the field has the bar to itself. */}
        <span className="contents group-has-[[data-renaming]]/nav:hidden">
          <DroneStatus />
        </span>
      </div>

      <div className="flex max-w-[70%] shrink-0 items-center gap-2">
        <SafetyStatus />
        <IconButton
          label={rightOpen ? 'Hide live session panel' : 'Show live session panel'}
          shortcut={shortcutLabel('B', { alt: true })}
          pressed={rightOpen}
          onClick={toggleRight}
        >
          <PanelRight />
        </IconButton>
      </div>
    </header>
  )
}
