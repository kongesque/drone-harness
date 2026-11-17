import { useState } from 'react'
import { ChevronDown } from 'lucide-react'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import { OUTCOME_LABEL, STRATEGY_LABEL } from '@/lib/labels'
import { missionTitle } from '@/lib/status'
import { useChatsStore, useRenameMission } from '@/store/chats'
import { useLayoutStore } from '@/store/layout'
import { useShownChatId, useVisibleRunIds } from '@/store/live'
import { goHome } from '@/store/navigation'
import { useMissionStore } from '@/store/mission'
import { DeleteMissionDialog, MissionMenuContent, RenameField } from './MissionActions'

function scrollToRun(runId: string) {
  document.getElementById(`run-${runId}`)?.scrollIntoView({
    behavior: window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth',
    block: 'start',
  })
}

const CHEVRON_BOX =
  'grid size-8 shrink-0 place-items-center rounded-lg text-text-secondary transition-colors duration-[120ms] ease-out group-hover:bg-accent group-hover:text-foreground group-data-[state=open]:bg-accent group-data-[state=open]:text-foreground'

/**
 * The mission's name in the top bar, always with a chevron beside it. A saved mission's chevron
 * opens the same options as its ⋯ in the sidebar: Rename, in place here, and Delete. Any other
 * mission (a recording, or one the server has not saved) lists its runs, to scroll to one.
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

  // While a mission loads its name is already known from the list; nothing else is yet.
  if (opening) {
    return <span className="max-w-[9rem] truncate px-1.5 font-medium sm:max-w-[18rem]">{openingTitle ?? ''}</span>
  }

  if (editing && chat) {
    return (
      <RenameField
        title={chat.title}
        onDone={(value) => void saveName(value)}
        onCancel={() => setEditing(false)}
        className="h-8 w-[min(18rem,40vw)] font-medium"
      />
    )
  }

  return (
    <div className="flex min-w-0 items-center gap-1.5">
      {chat ? (
        <DropdownMenu open={menuOpen} onOpenChange={setMenuOpen}>
          {/* The name and the chevron are one trigger, so the menu can span them. The chevron keeps
              a square of its own. */}
          <DropdownMenuTrigger asChild>
            <button
              type="button"
              aria-label={`Options for ${chat.title}`}
              title={reason ?? title}
              className="group flex h-9 min-w-0 items-center gap-1.5 rounded-lg text-left focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
            >
              <span className="max-w-[9rem] truncate px-1.5 font-medium sm:max-w-[18rem]">{title}</span>
              <span
                aria-hidden
                className={CHEVRON_BOX}
              >
                <ChevronDown className="size-4" />
              </span>
            </button>
          </DropdownMenuTrigger>
          {/* As wide as the name and chevron, right edges lined up with the chevron; a short name
              gets a little extra width to the left so the items still fit. */}
          <MissionMenuContent
            align="end"
            sideOffset={6}
            className="w-(--radix-dropdown-menu-trigger-width) min-w-40"
            close={() => setMenuOpen(false)}
            onRename={() => setEditing(true)}
            onDelete={() => setConfirming(true)}
          />
        </DropdownMenu>
      ) : (
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <button
              type="button"
              aria-label={`Runs in ${title}`}
              className="group flex h-9 min-w-0 items-center gap-1.5 rounded-lg text-left focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
            >
              <span className="max-w-[9rem] truncate px-1.5 font-medium sm:max-w-[18rem]">{title}</span>
              <span aria-hidden className={CHEVRON_BOX}>
                <ChevronDown className="size-4" />
              </span>
            </button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="start" sideOffset={6} className="w-72">
            <DropdownMenuLabel className="text-xs text-muted-foreground">Runs in this mission</DropdownMenuLabel>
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
