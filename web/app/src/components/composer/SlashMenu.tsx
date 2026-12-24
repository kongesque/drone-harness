import type { PointerEvent } from 'react'
import type { CommandMatch, SlashCommand } from '@/lib/commands'
import { FLOATING_SURFACE, HOVER_TRANSITION, MENU_ITEM } from '@/components/ui/surface'
import { cn } from '@/lib/utils'

/** Handlers for the press-and-hold on a command that cannot be undone (see useHoldToConfirm). */
interface HoldBind {
  onPointerDown: (event: PointerEvent<HTMLElement>) => void
  onPointerUp: () => void
  onPointerLeave: () => void
  onPointerCancel: () => void
}

/** The command name with the typed letters picked out: "/land" typed as "l" shows the "l" bright. */
function Name({ match, danger }: { match: CommandMatch; danger: boolean }) {
  const { name } = match.command
  // Nothing typed yet: the names are what you came to read.
  if (match.end === match.start) return <span className={cn('font-medium', danger && 'text-danger')}>/{name}</span>
  return (
    <span className="font-medium">
      <span className={danger ? 'text-danger/70' : 'text-muted-foreground'}>/{name.slice(0, match.start)}</span>
      <span className={danger ? 'text-danger' : 'text-foreground'}>{name.slice(match.start, match.end)}</span>
      <span className={danger ? 'text-danger/70' : 'text-muted-foreground'}>{name.slice(match.end)}</span>
    </span>
  )
}

/**
 * The list that opens above the message box when you type "/". Arrow keys move through the
 * commands that can run now, Enter runs one, and a command that cannot be undone (kill) needs
 * Enter, or a pointer press, held for a second: its row fills while you hold. Rows keep the
 * text box focused, so you can keep typing to narrow the list.
 */
export function SlashMenu({
  id,
  matches,
  activeIndex,
  holdProgress,
  holdBind,
  escHovers,
  onPick,
  onHover,
}: {
  id: string
  matches: readonly CommandMatch[]
  activeIndex: number
  /** 0 to 1, for the active row when it needs a hold. */
  holdProgress: number
  holdBind: HoldBind
  /** Esc would do the same as /hover right now, so its row says so. */
  escHovers: boolean
  onPick: (command: SlashCommand) => void
  onHover: (index: number) => void
}) {
  return (
    <div
      id={id}
      role="listbox"
      aria-label="Drone commands"
      onMouseDown={(event) => event.preventDefault()}
      className={cn(
        FLOATING_SURFACE,
        'absolute right-0 bottom-full left-0 mb-2 overflow-hidden p-1 motion-safe:animate-in motion-safe:fade-in motion-safe:slide-in-from-bottom-1 motion-safe:duration-150',
      )}
    >
      {matches.map((match, index) => {
        const active = index === activeIndex
        const hold = match.command.confirm === true
        return (
          <div
            key={match.command.name}
            id={`${id}-${match.command.name}`}
            role="option"
            aria-selected={active}
            aria-disabled={!match.available}
            onMouseEnter={() => match.available && onHover(index)}
            onClick={hold ? undefined : () => match.available && onPick(match.command)}
            {...(hold && match.available ? holdBind : {})}
            className={cn(
              MENU_ITEM,
              HOVER_TRANSITION,
              'gap-3 overflow-hidden',
              match.available ? 'cursor-pointer' : 'cursor-default opacity-50',
              active && match.available && (hold ? 'bg-danger/10 dark:bg-danger/15' : 'bg-accent'),
            )}
          >
            {hold && active && (
              <span aria-hidden className="absolute inset-y-0 left-0 bg-danger/25" style={{ width: `${holdProgress * 100}%` }} />
            )}
            <span className="relative w-18 shrink-0">
              <Name match={match} danger={hold && match.available} />
            </span>
            <span className="relative min-w-0 flex-1 truncate text-text-secondary">{match.command.description}</span>
            <span className={cn('relative shrink-0 text-xs text-muted-foreground', !match.available && 'max-sm:hidden')}>
              {!match.available
                ? 'Not available'
                : hold
                  ? 'Hold Enter, 1 s'
                  : escHovers && match.command.action === 'hold'
                    ? 'Esc'
                    : active
                      ? 'Enter'
                      : ''}
            </span>
          </div>
        )
      })}
    </div>
  )
}
