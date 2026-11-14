import { useId, useState, type KeyboardEvent } from 'react'
import { Drone, Search } from 'lucide-react'
import { Dialog, DialogContent, DialogTitle } from '@/components/ui/dialog'
import { requestHoldIfPossible } from '@/hooks/useEscapeHold'
import { cn } from '@/lib/utils'
import { describeFixtures } from '@/sources/fixtures'
import { useLayoutStore } from '@/store/layout'
import { usePlayerStore } from '@/store/player'

const MISSIONS = describeFixtures()

function Palette({ onClose }: { onClose: () => void }) {
  const [query, setQuery] = useState('')
  const [active, setActive] = useState(0)
  const listId = useId()
  const load = usePlayerStore((state) => state.load)

  const needle = query.trim().toLowerCase()
  const results = MISSIONS.filter((mission) =>
    `${mission.title} ${mission.instruction}`.toLowerCase().includes(needle),
  )
  const current = Math.min(active, results.length - 1)

  const choose = (name: string) => {
    onClose()
    load(name)
  }

  const onKeyDown = (event: KeyboardEvent<HTMLInputElement>) => {
    if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault()
      if (results.length > 0) setActive((current + (event.key === 'ArrowDown' ? 1 : -1) + results.length) % results.length)
    } else if (event.key === 'Enter' && !event.nativeEvent.isComposing && results[current]) {
      event.preventDefault()
      choose(results[current].name)
    }
  }

  return (
    <>
      <div className="flex h-14 items-center gap-3 border-b-[0.5px] border-border px-5">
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
          aria-activedescendant={results[current] ? `${listId}-${results[current].name}` : undefined}
          aria-label="Search missions"
          className="min-w-0 flex-1 bg-transparent outline-none placeholder:text-muted-foreground"
        />
      </div>

      <div id={listId} role="listbox" aria-label="Missions" className="max-h-[min(420px,50vh)] overflow-y-auto p-2">
        {results.length === 0 ? (
          <p className="px-3 py-8 text-center text-text-secondary">No missions match.</p>
        ) : (
          results.map((mission, index) => (
            <div
              key={mission.name}
              id={`${listId}-${mission.name}`}
              role="option"
              aria-selected={index === current}
              onMouseMove={() => setActive(index)}
              onClick={() => choose(mission.name)}
              className={cn(
                'flex h-14 cursor-pointer items-center gap-3 rounded-row px-3',
                index === current && 'bg-accent',
              )}
            >
              <span className="grid size-7 shrink-0 place-items-center rounded-md bg-muted text-text-secondary" aria-hidden>
                <Drone className="size-4" />
              </span>
              <span className="min-w-0 flex-1">
                <span className="block truncate">{mission.title}</span>
                <span className="block truncate text-xs text-muted-foreground">{mission.instruction}</span>
              </span>
            </div>
          ))
        )}
      </div>
    </>
  )
}

/**
 * Search, as a small dialog: a box and the missions that match it. It only finds missions (the
 * recorded runs); choosing one opens it. Arrow keys move, Enter opens. Esc is still Hold while a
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
        className="top-[34%] w-[min(560px,calc(100vw-48px))] overflow-hidden rounded-dialog border border-border-strong/50 bg-popover shadow-2xl"
      >
        <DialogTitle className="sr-only">Search missions</DialogTitle>
        <Palette onClose={() => setOpen(false)} />
      </DialogContent>
    </Dialog>
  )
}
