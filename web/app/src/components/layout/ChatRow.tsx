import { useEffect, useRef, useState, type KeyboardEvent } from 'react'
import { Ellipsis, Pencil, Trash2 } from 'lucide-react'
import { Dialog, DialogClose, DialogContent, DialogTitle } from '@/components/ui/dialog'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import { cn } from '@/lib/utils'
import type { ChatSummary } from '@/sources/chats'
import { useChatsStore } from '@/store/chats'

const ROW =
  'group/row relative flex h-9 w-full items-center rounded-row transition-colors duration-[120ms] ease-out hover:bg-accent focus-within:bg-accent'

const BUTTON =
  'h-8 rounded-row px-3 text-sm font-medium transition-opacity duration-[120ms] ease-out hover:opacity-90 focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none'

/**
 * One saved mission in the sidebar. Clicking it opens it; the ⋯ button (shown on hover, focus,
 * or for the open mission) has Rename, which edits the name in place, and Delete, which asks
 * first because the mission's runs and flight data are removed for good.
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
  const rename = useChatsStore((state) => state.rename)
  const remove = useChatsStore((state) => state.remove)
  const [menuOpen, setMenuOpen] = useState(false)
  const [editing, setEditing] = useState(false)
  const [confirming, setConfirming] = useState(false)
  const [reason, setReason] = useState<string | null>(null)
  // Set when Rename or Delete is chosen: the menu must not hand focus back to ⋯ as it closes.
  const keepFocus = useRef(false)

  const saveName = async (title: string) => {
    setEditing(false)
    if (title.trim() === chat.title || !title.trim()) return
    const result = await rename(chat.id, title)
    setReason(result.accepted ? null : (result.reason ?? 'Not renamed.'))
  }

  const confirmDelete = async () => {
    const result = await remove(chat.id)
    if (result.accepted) {
      setConfirming(false)
      setReason(null)
      onDeleted()
    } else {
      setReason(result.reason ?? 'Not deleted.')
    }
  }

  return (
    <li>
      <div className={cn(ROW, current && 'bg-accent font-medium', menuOpen && 'bg-accent')}>
        {editing ? (
          <RenameField title={chat.title} onDone={(title) => void saveName(title)} onCancel={() => setEditing(false)} />
        ) : (
          <button
            type="button"
            aria-current={current ? 'true' : undefined}
            onClick={onOpen}
            title={chat.title}
            className="flex h-full min-w-0 flex-1 items-center rounded-row pr-9 pl-3 text-left focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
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
                  'absolute right-1 grid size-7 place-items-center rounded-md text-text-secondary transition-opacity duration-[120ms] ease-out hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none',
                  // Always reachable by keyboard and touch; on a mouse it shows on hover.
                  current || menuOpen
                    ? 'opacity-100'
                    : 'opacity-0 group-hover/row:opacity-100 group-focus-within/row:opacity-100 pointer-coarse:opacity-100',
                )}
              >
                <Ellipsis className="size-4" aria-hidden />
              </button>
            </DropdownMenuTrigger>
            <DropdownMenuContent
              align="start"
              side="right"
              className="w-44"
              onCloseAutoFocus={(event) => {
                if (keepFocus.current) event.preventDefault()
                keepFocus.current = false
              }}
            >
              <DropdownMenuItem
                onSelect={() => {
                  keepFocus.current = true
                  setEditing(true)
                }}
              >
                <Pencil aria-hidden />
                Rename
              </DropdownMenuItem>
              <DropdownMenuItem
                onSelect={() => {
                  keepFocus.current = true
                  setConfirming(true)
                }}
                className="text-danger focus:text-danger [&_svg]:text-danger"
              >
                <Trash2 aria-hidden />
                Delete
              </DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
        )}
      </div>
      {reason && !confirming && (
        <p role="status" className="px-3 pt-1 pb-1.5 text-xs text-text-secondary">
          {reason}
        </p>
      )}

      <Dialog open={confirming} onOpenChange={(open) => (setConfirming(open), open || setReason(null))}>
        <DialogContent className="w-[min(26rem,calc(100vw-2rem))] rounded-dialog border-[0.5px] border-border bg-popover p-6 shadow-2xl">
          <DialogTitle className="text-base font-medium">Delete this mission?</DialogTitle>
          <p className="mt-2 text-sm text-text-secondary">
            “{chat.title}” and its {chat.runs === 1 ? 'run' : `${chat.runs} runs`}, with the flight data, are removed
            from this computer. This cannot be undone.
          </p>
          {reason && (
            <p role="status" className="mt-3 text-sm text-danger">
              {reason}
            </p>
          )}
          <div className="mt-6 flex justify-end gap-2">
            <DialogClose asChild>
              <button type="button" className={cn(BUTTON, 'bg-muted text-foreground')}>
                Cancel
              </button>
            </DialogClose>
            <button type="button" onClick={() => void confirmDelete()} className={cn(BUTTON, 'bg-danger text-white')}>
              Delete
            </button>
          </div>
        </DialogContent>
      </Dialog>
    </li>
  )
}

/** The name, editable in place. Enter or leaving the field saves; Esc cancels (and is not a Hold). */
function RenameField({
  title,
  onDone,
  onCancel,
}: {
  title: string
  onDone: (title: string) => void
  onCancel: () => void
}) {
  const field = useRef<HTMLInputElement>(null)
  const [value, setValue] = useState(title)
  const finished = useRef(false)

  useEffect(() => {
    field.current?.focus()
    field.current?.select()
  }, [])

  const finish = (save: boolean) => {
    if (finished.current) return
    finished.current = true
    if (save) onDone(value)
    else onCancel()
  }

  const onKeyDown = (event: KeyboardEvent<HTMLInputElement>) => {
    if (event.key === 'Enter' && !event.nativeEvent.isComposing) {
      event.preventDefault()
      finish(true)
    } else if (event.key === 'Escape') {
      // Marked as used, so the page-wide Esc-is-Hold handler leaves it alone.
      event.preventDefault()
      finish(false)
    }
  }

  return (
    <input
      ref={field}
      value={value}
      maxLength={80}
      aria-label="Mission name"
      onChange={(event) => setValue(event.target.value)}
      onKeyDown={onKeyDown}
      onBlur={() => finish(true)}
      className="mx-1 h-7 min-w-0 flex-1 rounded-md border-[0.5px] border-border-strong bg-background px-2 text-sm outline-none focus-visible:ring-2 focus-visible:ring-ring"
    />
  )
}
