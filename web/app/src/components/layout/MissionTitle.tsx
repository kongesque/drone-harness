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
      <span className="max-w-[9rem] truncate px-1.5 font-medium sm:max-w-[18rem]" title={reason ?? title}>
        {title}
      </span>
      {chat && (
        <DropdownMenu open={menuOpen} onOpenChange={setMenuOpen}>
          <DropdownMenuTrigger asChild>
            <button
              type="button"
              aria-label={`Options for ${chat.title}`}
              className="grid size-8 shrink-0 place-items-center rounded-lg bg-accent/60 text-text-secondary transition-colors duration-[120ms] ease-out hover:bg-accent hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none data-[state=open]:bg-accent data-[state=open]:text-foreground"
            >
              <ChevronDown className="size-4" aria-hidden />
            </button>
          </DropdownMenuTrigger>
          <MissionMenuContent
            align="start"
            close={() => setMenuOpen(false)}
            onRename={() => setEditing(true)}
            onDelete={() => setConfirming(true)}
          />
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
            newMission()
            setRightOpen(false)
          }}
        />
      )}
    </div>
  )
}
