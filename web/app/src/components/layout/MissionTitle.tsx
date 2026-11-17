import { useState } from 'react'
import { ChevronDown } from 'lucide-react'
import { DropdownMenu, DropdownMenuTrigger } from '@/components/ui/dropdown-menu'
import { missionTitle } from '@/lib/status'
import { useChatsStore, useRenameMission } from '@/store/chats'
import { useLayoutStore } from '@/store/layout'
import { newMission, useShownChatId, useVisibleRunIds } from '@/store/live'
import { useMissionStore } from '@/store/mission'
import { DeleteMissionDialog, MissionMenuContent, RenameField } from './MissionActions'

/**
 * The mission's name in the top bar. A saved mission has a chevron beside it that opens the same
 * options as its ⋯ in the sidebar: Rename, in place here, and Delete. A recording, or a mission
 * on a server that saves nothing, shows just its name.
 */
export function MissionTitle() {
  const runIds = useVisibleRunIds()
  const chatId = useShownChatId()
  const chat = useChatsStore((state) => (chatId ? state.chats.find((item) => item.id === chatId) : undefined))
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
                className="grid size-8 shrink-0 place-items-center rounded-lg bg-accent/60 text-text-secondary transition-colors duration-[120ms] ease-out group-hover:bg-accent group-hover:text-foreground group-data-[state=open]:bg-accent group-data-[state=open]:text-foreground"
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
        <span className="max-w-[9rem] truncate px-1.5 font-medium sm:max-w-[18rem]" title={title}>
          {title}
        </span>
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
            newMission()
            setRightOpen(false)
          }}
        />
      )}
    </div>
  )
}
