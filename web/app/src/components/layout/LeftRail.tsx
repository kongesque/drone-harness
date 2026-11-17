import { useId, useState } from 'react'
import { ChevronRight, Plus, Search, Settings } from 'lucide-react'
import { fixtureTitle } from '@/lib/labels'
import { shortcutLabel } from '@/lib/shortcuts'
import { cn } from '@/lib/utils'
import { FIXTURE_NAMES } from '@/sources/fixtures'
import { useRail } from '@/hooks/useRail'
import { useLayoutStore } from '@/store/layout'
import { useChatsStore } from '@/store/chats'
import { useLiveStore, useShownChatId } from '@/store/live'
import { goHome, goToChat, goToRecording } from '@/store/navigation'
import { usePlayerStore } from '@/store/player'
import { ChatRow } from './ChatRow'
import { IconButton } from './IconButton'

/** Every row in the rail is 36 px high with the same inset, so text lines up with the thread gutter. */
const row =
  'flex h-9 w-full items-center gap-3 rounded-row px-3 text-left transition-colors duration-[120ms] ease-out hover:bg-accent focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none'

/**
 * The left rail: "New mission", recent missions, and settings. It is 280 px wide and, when toggled
 * off from the top bar, disappears completely (no icon strip). It opens and shuts at once;
 * the inner column keeps its width so nothing reflows mid-animation. With a flight server that
 * saves missions, "Recent" lists them, newest first, each with a ⋯ menu to rename or delete it;
 * the mission still flying opens live, earlier ones replay. Without a server it lists the
 * recorded runs. The list folds away when its label is clicked. "New mission" goes back to the
 * live server when one is running.
 */
export function LeftRail() {
  const { open, overlay, dismiss } = useRail()
  const live = useLiveStore((state) => state.active)
  const fixture = usePlayerStore((state) => state.fixture)
  const current = live ? null : fixture
  const available = useLiveStore((state) => state.available)
  const saving = useChatsStore((state) => state.saving)
  const loaded = useChatsStore((state) => state.loaded)
  const chats = useChatsStore((state) => state.chats)
  const opening = useChatsStore((state) => state.opening)
  // The mission being opened is the selected one right away, before its events arrive.
  const shownChat = useShownChatId()
  const selectedChat = opening ?? shownChat
  const showChats = available === true && loaded && saving
  // Until the server has answered, the list is skeleton rows, not the recorded runs it would swap out.
  const listPending = available === null || (available === true && !loaded)
  const openError = useChatsStore((state) => state.openError)
  const setRightOpen = useLayoutStore((state) => state.setRightOpen)
  const setSettingsOpen = useLayoutStore((state) => state.setSettingsOpen)
  const setSearchOpen = useLayoutStore((state) => state.setSearchOpen)
  const [recentOpen, setRecentOpen] = useState(true)
  const listId = useId()

  const newMission = () => {
    goHome()
    setRightOpen(false)
    dismiss()
  }
  const openMission = (name: string) => {
    goToRecording(name)
    dismiss()
  }
  const openSaved = (id: string) => {
    void goToChat(id)
    dismiss()
  }

  return (
    <>
      {/* On a narrow screen the sidebar is a drawer, and the page behind it is dimmed. */}
      {overlay && open && <div className="fixed inset-0 z-30 bg-overlay" onClick={dismiss} aria-hidden />}
      <aside
        aria-label="Missions"
        inert={!open}
        className={cn(
          'shrink-0 overflow-hidden bg-sidebar',
          overlay && 'absolute inset-y-0 left-0 z-40',
          open ? 'w-[280px] max-w-[85vw] border-r-[0.5px] border-sidebar-border' : 'w-0',
          overlay && open && 'shadow-2xl',
        )}
      >
      <div className="flex h-full w-full flex-col px-3 pb-3">
        {/* The sidebar toggle sits at the left of this row (the app shell keeps it in that corner);
            search is at the right. */}
        <div className="flex h-12 shrink-0 items-center justify-end">
          <IconButton label="Search" shortcut={shortcutLabel('K')} onClick={() => {
              setSearchOpen(true)
              dismiss()
            }}>
            <Search />
          </IconButton>
        </div>
        <button type="button" className={cn(row, 'font-medium')} onClick={newMission}>
          <Plus className="size-4 shrink-0" aria-hidden />
          New mission
        </button>

        <nav aria-label="Recent missions" className="mt-6 min-h-0 flex-1 overflow-y-auto">
          <button
            type="button"
            aria-expanded={recentOpen}
            aria-controls={listId}
            onClick={() => setRecentOpen((open) => !open)}
            className="group mb-1 flex h-7 items-center gap-1 rounded-row px-3 text-xs text-muted-foreground transition-colors duration-[120ms] ease-out hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
          >
            Recent
            <ChevronRight
              className={cn('size-3.5 transition-transform duration-200 ease-soft', recentOpen && 'rotate-90')}
              aria-hidden
            />
          </button>
          {/* The row height animates between 0 and its content; inert keeps a folded list out of the tab order. */}
          <div
            id={listId}
            inert={!recentOpen}
            className={cn(
              'grid transition-[grid-template-rows] duration-200 ease-soft motion-reduce:transition-none',
              recentOpen ? 'grid-rows-[1fr]' : 'grid-rows-[0fr]',
            )}
          >
            <ul className="min-h-0 space-y-0.5 overflow-hidden">
              {listPending
                ? ['w-2/3', 'w-1/2', 'w-3/5'].map((width) => (
                    <li key={width} className="flex h-9 items-center px-3" aria-hidden>
                      <div className={cn('h-3.5 rounded-md bg-muted motion-safe:animate-pulse', width)} />
                    </li>
                  ))
                : showChats
                ? chats.map((chat) => (
                    <ChatRow
                      key={chat.id}
                      chat={chat}
                      current={selectedChat === chat.id}
                      onOpen={() => openSaved(chat.id)}
                      onDeleted={() => {
                        if (shownChat === chat.id) goHome()
                      }}
                    />
                  ))
                : FIXTURE_NAMES.map((name) => (
                    <li key={name}>
                      <button
                        type="button"
                        aria-current={current === name ? 'true' : undefined}
                        onClick={() => openMission(name)}
                        className={cn(row, current === name && 'bg-accent font-medium')}
                      >
                        <span className="truncate">{fixtureTitle(name)}</span>
                      </button>
                    </li>
                  ))}
              {showChats && chats.length === 0 && (
                <li className="px-3 py-2 text-sm text-muted-foreground">No missions yet</li>
              )}
            </ul>
            {openError && (
              <p role="status" className="px-3 pt-1 text-xs text-text-secondary">
                {openError}
              </p>
            )}
          </div>
        </nav>

        <button type="button" className={row} onClick={() => {
            setSettingsOpen(true)
            dismiss()
          }}>
          <Settings className="size-4 shrink-0" aria-hidden />
          Settings
        </button>
      </div>
      </aside>
    </>
  )
}
