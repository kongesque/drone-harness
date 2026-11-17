import { useEffect, useRef, useState, type KeyboardEvent } from 'react'
import { Ellipsis } from 'lucide-react'
import { DropdownMenu, DropdownMenuTrigger } from '@/components/ui/dropdown-menu'
import { cn } from '@/lib/utils'
import type { ChatSummary } from '@/sources/chats'
import { useRenameMission } from '@/store/chats'
import { DeleteMissionDialog, MissionMenuContent, RenameField } from './MissionActions'

const ROW =
  'group/row relative flex h-9 w-full items-center rounded-row transition-colors duration-[120ms] ease-out hover:bg-accent focus-within:bg-accent'

/**
 * One saved mission in the sidebar. Clicking it opens it; double-clicking it (or F2) renames it in
 * place: the row itself becomes the field, a step brighter than a selected row, with the name
 * selected where it was and the ⋯ out of the way. No outline or box: a list row stays a row.
 * The ⋯ button (shown on hover, focus, or for the open mission) has the mission's options
 * (MissionActions): Rename and Delete.
 */
export function ChatRow({
  chat,
  current,
  onOpen,
  onDeleted,
}: {
  chat: ChatSummary
  current: boolean
  onOpen: () => void
  /** Called after the server deleted it, so an open view can move away. */
  onDeleted: () => void
}) {
  const rename = useRenameMission(chat)
  const [menuOpen, setMenuOpen] = useState(false)
  const [editing, setEditing] = useState(false)
  const [confirming, setConfirming] = useState(false)
  const [reason, setReason] = useState<string | null>(null)

  const saveName = async (title: string) => {
    setEditing(false)
    setReason(await rename(title))
  }

  // When the rename ends, focus goes back to the row, so the keyboard picks up where it was.
  const rowButton = useRef<HTMLButtonElement>(null)
  const wasEditing = useRef(false)
  useEffect(() => {
    if (wasEditing.current && !editing) rowButton.current?.focus()
    wasEditing.current = editing
  }, [editing])

  const onRowKeyDown = (event: KeyboardEvent<HTMLButtonElement>) => {
    if (event.key === 'F2') {
      event.preventDefault()
      setEditing(true)
    }
  }

  return (
    <li>
      <div
        className={cn(
          ROW,
          current && 'bg-accent font-medium',
          menuOpen && 'bg-accent',
          // While renaming, the row is one step brighter than selected (8% → 14%): that alone says
          // "this one is being edited", with no outline or box drawn inside the list.
          editing && 'bg-foreground/14 hover:bg-foreground/14 focus-within:bg-foreground/14',
        )}
      >
        {editing ? (
          <RenameField
            title={chat.title}
            onDone={(title) => void saveName(title)}
            onCancel={() => setEditing(false)}
            // The row's own box and padding (12 px, like the name below), so the text stays put.
            className="h-9 w-full flex-1 rounded-row border-0 bg-transparent px-3 focus-visible:ring-0"
          />
        ) : (
          <button
            ref={rowButton}
            type="button"
            aria-current={current ? 'true' : undefined}
            // The open mission is already on screen: a click (such as the first half of a
            // double-click) does not reload it.
            onClick={() => {
              if (!current) onOpen()
            }}
            onDoubleClick={() => setEditing(true)}
            onKeyDown={onRowKeyDown}
            title={chat.title}
            className="flex h-full min-w-0 flex-1 items-center rounded-row pr-9 pl-3 text-left select-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
          >
            <span className="truncate">{chat.title}</span>
          </button>
        )}
        {!editing && (
          <DropdownMenu open={menuOpen} onOpenChange={setMenuOpen}>
            <DropdownMenuTrigger asChild>
              <button
                type="button"
                aria-label={`Options for ${chat.title}`}
                className={cn(
                  // A lighter square of its own only while hovered or while its menu is open. It sits 4 px
                  // inside the 10 px row, so its corners are 6 px.
                  'absolute right-1 grid size-7 place-items-center rounded-inset text-foreground transition-[opacity,background-color] duration-[120ms] ease-out hover:bg-foreground/10 focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none data-[state=open]:bg-foreground/10',
                  // Always reachable by keyboard and touch; on a mouse it shows on hover.
                  current || menuOpen
                    ? 'opacity-100'
                    : 'opacity-0 group-hover/row:opacity-100 group-focus-within/row:opacity-100 pointer-coarse:opacity-100',
                )}
              >
                <Ellipsis className="size-4" aria-hidden />
              </button>
            </DropdownMenuTrigger>
            {/* Just under the row, its right edge lined up with the ⋯ button; above the row when
                there is no room below. The button sits 4 px inside the row, so 8 px from the button
                leaves a 4 px gap under the row. */}
            <MissionMenuContent
              align="end"
              side="bottom"
              sideOffset={8}
              className="w-56"
              collisionPadding={8}
              onRename={() => setEditing(true)}
              onDelete={() => setConfirming(true)}
            />
          </DropdownMenu>
        )}
      </div>
      {reason && (
        <p role="status" className="px-3 pt-1 pb-1.5 text-xs text-text-secondary">
          {reason}
        </p>
      )}
      <DeleteMissionDialog chat={chat} open={confirming} onOpenChange={setConfirming} onDeleted={onDeleted} />
    </li>
  )
}
