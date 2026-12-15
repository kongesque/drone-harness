import { useId, useState, type KeyboardEvent } from 'react'
import { Drone, Search, X } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Dialog, DialogClose, DialogContent, DialogTitle } from '@/components/ui/dialog'
import { DIALOG_SURFACE, MENU_ITEM } from '@/components/ui/surface'
import { requestHoldIfPossible } from '@/hooks/useEscapeHold'
import { cn } from '@/lib/utils'
import type { ChatSummary } from '@/sources/chats'
import { useChatsStore } from '@/store/chats'
import { useLayoutStore } from '@/store/layout'
import { goToChat } from '@/store/navigation'

const MODE_LABEL = { sim: 'Simulator', real: 'Drone' } as const

/** "2 runs · Simulator": enough to tell two missions with similar names apart. */
function describe(chat: ChatSummary): string {
  return `${chat.runs === 1 ? '1 run' : `${chat.runs} runs`} · ${MODE_LABEL[chat.mode]}`
}

function Palette({ onClose }: { onClose: () => void }) {
  const [query, setQuery] = useState('')
  const [active, setActive] = useState(0)
  const listId = useId()
  const missions = useChatsStore((state) => state.chats)

  const needle = query.trim().toLowerCase()
  const results = missions.filter((mission) => mission.title.toLowerCase().includes(needle))
  const current = Math.min(active, results.length - 1)

  const choose = (id: string) => {
    onClose()
    void goToChat(id)
  }

  const onKeyDown = (event: KeyboardEvent<HTMLInputElement>) => {
    if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault()
      if (results.length > 0) setActive((current + (event.key === 'ArrowDown' ? 1 : -1) + results.length) % results.length)
    } else if (event.key === 'Enter' && !event.nativeEvent.isComposing && results[current]) {
      event.preventDefault()
      choose(results[current].id)
    }
  }

  return (
    <>
      <div className="flex h-14 items-center gap-3 border-b-[0.5px] border-border px-4">
        <Search className="size-4 shrink-0 text-muted-foreground" aria-hidden />
        <input
          autoFocus
          value={query}
          onChange={(event) => {
            setQuery(event.target.value)
            setActive(0)
          }}
          onKeyDown={onKeyDown}
          placeholder="Search"
          role="combobox"
          aria-expanded
          aria-controls={listId}
          aria-activedescendant={results[current] ? `${listId}-${results[current].id}` : undefined}
          aria-label="Search missions"
          className="min-w-0 flex-1 bg-transparent outline-none placeholder:text-muted-foreground"
        />
        <DialogClose asChild>
          <Button variant="ghost" size="icon" aria-label="Close search">
            <X aria-hidden />
          </Button>
        </DialogClose>
      </div>

      <div id={listId} role="listbox" aria-label="Missions" className="scrollbar-quiet max-h-[min(420px,50dvh)] overflow-y-auto overscroll-contain p-1">
        {results.length === 0 ? (
          <p className="px-3 py-8 text-center text-text-secondary">
            {missions.length === 0 ? 'No saved missions yet.' : 'No missions match.'}
          </p>
        ) : (
          results.map((mission, index) => (
            <div
              key={mission.id}
              id={`${listId}-${mission.id}`}
              role="option"
              aria-selected={index === current}
              onMouseMove={() => setActive(index)}
              onClick={() => choose(mission.id)}
              // 10 px rows 4 px inside the 14 px dialog; the icon and the search glass both start 16 px in.
              className={cn(MENU_ITEM, 'min-h-14 cursor-pointer gap-3', index === current && 'bg-accent')}
            >
              <span className="grid size-7 shrink-0 place-items-center rounded-md bg-muted text-text-secondary" aria-hidden>
                <Drone className="size-4" />
              </span>
              <span className="min-w-0 flex-1">
                <span className="block truncate">{mission.title}</span>
                <span className="block truncate text-xs text-muted-foreground">{describe(mission)}</span>
              </span>
            </div>
          ))
        )}
      </div>
    </>
  )
}

/**
 * Search, as a small dialog: a box and the saved missions whose names match it, newest first;
 * choosing one opens it. Arrow keys move, Enter opens. Esc is still Hold while a
 * drone can be held, so it closes on Esc only when there is nothing to hold.
 */
export function SearchDialog() {
  const open = useLayoutStore((state) => state.searchOpen)
  const setOpen = useLayoutStore((state) => state.setSearchOpen)

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogContent
        aria-describedby={undefined}
        onEscapeKeyDown={(event) => {
          if (requestHoldIfPossible()) event.preventDefault()
        }}
        className={cn(DIALOG_SURFACE, 'w-[min(560px,calc(100vw-24px))] overflow-hidden bg-popover sm:[@media(min-height:600px)]:top-[34%]')}
      >
        <DialogTitle className="sr-only">Search missions</DialogTitle>
        <Palette onClose={() => setOpen(false)} />
      </DialogContent>
    </Dialog>
  )
}
