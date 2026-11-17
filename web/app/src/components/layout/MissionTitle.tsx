import { useEffect, useRef, useState } from 'react'
import { ChevronDown } from 'lucide-react'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import { FOCUS_RING, HOVER_TRANSITION } from '@/components/ui/surface'
import { OUTCOME_LABEL, STRATEGY_LABEL } from '@/lib/labels'
import { missionTitle } from '@/lib/status'
import { cn } from '@/lib/utils'
import { useChatsStore, useRenameMission } from '@/store/chats'
import { useLayoutStore } from '@/store/layout'
import { useShownChatId, useVisibleRunIds } from '@/store/live'
import { goHome } from '@/store/navigation'
import { useMissionStore } from '@/store/mission'
import { DeleteMissionDialog, MissionMenuContent, RENAME_FIELD, RenameField } from './MissionActions'

function scrollToRun(runId: string) {
  document.getElementById(`run-${runId}`)?.scrollIntoView({
    behavior: window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth',
    block: 'start',
  })
}

/** How wide the name may get, in the bar and while it is being edited. */
const NAME_LIMIT = 'max-w-[9rem] sm:max-w-[18rem]'
/**
 * The name: a 36 px box with 10 px of side padding. It is the same box whether it is plain text,
 * a button, or the field you rename it in, so the letters never move between those.
 */
const NAME = cn('h-9 truncate rounded-row px-2.5 leading-9 font-medium', NAME_LIMIT)

/** A 36 px square like the icon buttons beside it (drone status, the sidebar toggle). */
const CHEVRON_BOX = cn(
  'grid size-9 shrink-0 place-items-center rounded-row text-text-secondary',
  HOVER_TRANSITION,
)
const CHEVRON_BUTTON = cn(
  CHEVRON_BOX,
  'hover:bg-accent hover:text-foreground data-[state=open]:bg-accent data-[state=open]:text-foreground',
  FOCUS_RING,
)
/** For a mission that cannot be renamed, the name and the chevron are one trigger. */
const TRIGGER = cn('group flex min-w-0 items-center gap-1 rounded-row text-left', FOCUS_RING)

/**
 * The mission's name in the top bar, always with a chevron beside it. A saved mission's name is
 * renamed in place: click it (it shows a text cursor) and it becomes a field in the same spot that
 * grows with the text, with the chevron and drone status hidden until you finish. Its chevron
 * opens the same options as its ⋯ in the sidebar: Rename and Delete. Any other mission (a
 * recording, or one the server has not saved) lists its runs, to scroll to one.
 */
export function MissionTitle() {
  const runIds = useVisibleRunIds()
  const chatId = useShownChatId()
  const opening = useChatsStore((state) => state.opening)
  const openingTitle = useChatsStore((state) =>
    state.opening ? state.chats.find((item) => item.id === state.opening)?.title : undefined,
  )
  const chat = useChatsStore((state) => (chatId ? state.chats.find((item) => item.id === chatId) : undefined))
  const runs = useMissionStore((state) => state.mission.runs)
  const fallback = useMissionStore((state) => missionTitle(state.mission, runIds[0]))
  const title = chat?.title ?? fallback
  const setRightOpen = useLayoutStore((state) => state.setRightOpen)
  const rename = useRenameMission(chat)
  const [menuOpen, setMenuOpen] = useState(false)
  const [editing, setEditing] = useState(false)
  const [confirming, setConfirming] = useState(false)
  const [reason, setReason] = useState<string | null>(null)

  const saveName = async (value: string) => {
    setEditing(false)
    setReason(await rename(value))
  }

  // When the rename ends, focus goes back to the name, so the keyboard picks up where it was.
  const nameButton = useRef<HTMLButtonElement>(null)
  const wasEditing = useRef(false)
  useEffect(() => {
    if (wasEditing.current && !editing) nameButton.current?.focus()
    wasEditing.current = editing
  }, [editing])

  // While a mission loads its name is already known from the list; nothing else is yet. It keeps
  // the exact shape it will have (the name and the chevron's square), just inert, so nothing in
  // the bar moves when the mission arrives. TopNav keeps it hidden until the name is known.
  if (opening) {
    return (
      <div className="flex min-w-0 items-center gap-1" aria-busy="true">
        <span className={NAME}>{openingTitle ?? ''}</span>
        <span aria-hidden className={CHEVRON_BOX}>
          <ChevronDown className="size-4" />
        </span>
      </div>
    )
  }

  if (editing && chat) {
    return (
      <RenameField
        title={chat.title}
        onDone={(value) => void saveName(value)}
        onCancel={() => setEditing(false)}
        fit={NAME_LIMIT}
        // Same padding and weight as the name, so the letters stay put.
        className={cn(RENAME_FIELD, 'min-w-16 px-2.5 font-medium')}
      />
    )
  }

  return (
    <div className="flex min-w-0 items-center gap-1">
      {chat ? (
        <>
          <button
            ref={nameButton}
            type="button"
            aria-label={`Rename ${chat.title}`}
            title={reason ?? title}
            onClick={() => setEditing(true)}
            className={cn(NAME, 'cursor-text text-left hover:bg-accent', HOVER_TRANSITION, FOCUS_RING)}
          >
            {title}
          </button>
          <DropdownMenu open={menuOpen} onOpenChange={setMenuOpen}>
            <DropdownMenuTrigger asChild>
              <button type="button" aria-label={`Options for ${chat.title}`} className={CHEVRON_BUTTON}>
                <ChevronDown className="size-4" aria-hidden />
              </button>
            </DropdownMenuTrigger>
            {/* Just under the chevron, right edges lined up. */}
            <MissionMenuContent
              align="end"
              onRename={() => setEditing(true)}
              onDelete={() => setConfirming(true)}
            />
          </DropdownMenu>
        </>
      ) : (
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <button
              type="button"
              aria-label={`Runs in ${title}`}
              className={TRIGGER}
            >
              <span className={NAME}>{title}</span>
              <span
                aria-hidden
                className={cn(
                  CHEVRON_BOX,
                  'group-hover:bg-accent group-hover:text-foreground group-data-[state=open]:bg-accent group-data-[state=open]:text-foreground',
                )}
              >
                <ChevronDown className="size-4" />
              </span>
            </button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="start" className="w-72">
            <DropdownMenuLabel>Runs in this mission</DropdownMenuLabel>
            <DropdownMenuSeparator />
            {runIds.length === 0 ? (
              <DropdownMenuItem disabled>No runs yet</DropdownMenuItem>
            ) : (
              runIds.map((runId, index) => {
                const run = runs[runId]
                if (!run) return null
                return (
                  <DropdownMenuItem key={runId} onSelect={() => scrollToRun(runId)} className="justify-between gap-3">
                    <span>
                      Run {index + 1} · {STRATEGY_LABEL[run.strategy]}
                    </span>
                    <span className="text-xs text-muted-foreground">
                      {run.finished ? OUTCOME_LABEL[run.finished.outcome] : 'in progress'}
                    </span>
                  </DropdownMenuItem>
                )
              })
            )}
          </DropdownMenuContent>
        </DropdownMenu>
      )}
      {reason && (
        <span role="status" className="truncate text-xs text-text-secondary">
          {reason}
        </span>
      )}
      {chat && (
        <DeleteMissionDialog
          chat={chat}
          open={confirming}
          onOpenChange={setConfirming}
          onDeleted={() => {
            goHome()
            setRightOpen(false)
          }}
        />
      )}
    </div>
  )
}
