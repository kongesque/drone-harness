import { useEffect, useRef, useState, type ComponentProps, type KeyboardEvent } from 'react'
import { Pencil, Trash2 } from 'lucide-react'
import { Dialog, DialogClose, DialogContent, DialogTitle } from '@/components/ui/dialog'
import {
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuShortcut,
} from '@/components/ui/dropdown-menu'
import { cn } from '@/lib/utils'
import type { ChatSummary } from '@/sources/chats'
import { useChatsStore } from '@/store/chats'

/**
 * What a saved mission's options menu does, shared by the sidebar's ⋯ button and the top bar's
 * chevron: Rename (R), which edits the name in place, and Delete (D), which asks first.
 */

const BUTTON =
  'h-8 rounded-row px-3 text-sm font-medium transition-opacity duration-[120ms] ease-out hover:opacity-90 focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none'

/**
 * The menu's content. R and D choose their item at once while it is open. Choosing either
 * keeps focus from returning to the trigger, so the rename field or dialog gets it.
 */
export function MissionMenuContent({
  onRename,
  onDelete,
  close,
  className,
  ...props
}: {
  onRename: () => void
  onDelete: () => void
  /** Closes the menu (it is controlled by the caller). */
  close: () => void
} & Omit<ComponentProps<typeof DropdownMenuContent>, 'onCloseAutoFocus' | 'onKeyDown'>) {
  const keepFocus = useRef(false)
  const choose = (action: () => void) => {
    keepFocus.current = true
    action()
  }

  return (
    <DropdownMenuContent
      className={cn('w-48 p-1.5', className)}
      onCloseAutoFocus={(event) => {
        if (keepFocus.current) event.preventDefault()
        keepFocus.current = false
      }}
      onKeyDown={(event) => {
        if (event.metaKey || event.ctrlKey || event.altKey) return
        const key = event.key.toLowerCase()
        if (key !== 'r' && key !== 'd') return
        event.preventDefault()
        close()
        choose(key === 'r' ? onRename : onDelete)
      }}
      {...props}
    >
      <DropdownMenuItem onSelect={() => choose(onRename)} className="gap-2.5 px-2 py-1.5">
        <Pencil aria-hidden />
        Rename
        <DropdownMenuShortcut>R</DropdownMenuShortcut>
      </DropdownMenuItem>
      <DropdownMenuSeparator />
      <DropdownMenuItem
        onSelect={() => choose(onDelete)}
        className="gap-2.5 px-2 py-1.5 text-danger focus:text-danger [&_svg]:text-danger"
      >
        <Trash2 aria-hidden />
        Delete
        <DropdownMenuShortcut>D</DropdownMenuShortcut>
      </DropdownMenuItem>
    </DropdownMenuContent>
  )
}

/** The name, editable in place. Enter or leaving the field saves; Esc cancels (and is not a Hold). */
export function RenameField({
  title,
  onDone,
  onCancel,
  className,
}: {
  title: string
  onDone: (title: string) => void
  onCancel: () => void
  className?: string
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
      className={cn(
        'h-7 min-w-0 rounded-md border-[0.5px] border-border-strong bg-background px-2 text-sm outline-none focus-visible:ring-2 focus-visible:ring-ring',
        className,
      )}
    />
  )
}

/** Asks before deleting a saved mission, since its runs and flight data are removed for good. */
export function DeleteMissionDialog({
  chat,
  open,
  onOpenChange,
  onDeleted,
}: {
  chat: ChatSummary
  open: boolean
  onOpenChange: (open: boolean) => void
  /** Called after the server deleted it, so an open view can move away. */
  onDeleted: () => void
}) {
  const remove = useChatsStore((state) => state.remove)
  const [reason, setReason] = useState<string | null>(null)

  const confirm = async () => {
    const result = await remove(chat.id)
    if (!result.accepted) {
      setReason(result.reason ?? 'Not deleted.')
      return
    }
    setReason(null)
    onOpenChange(false)
    onDeleted()
  }

  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        if (!next) setReason(null)
        onOpenChange(next)
      }}
    >
      <DialogContent className="w-[min(26rem,calc(100vw-2rem))] rounded-dialog border-[0.5px] border-border bg-popover p-6 shadow-2xl">
        <DialogTitle className="text-base font-medium">Delete this mission?</DialogTitle>
        <p className="mt-2 text-sm text-text-secondary">
          “{chat.title}” and its {chat.runs === 1 ? 'run' : `${chat.runs} runs`}, with the flight data, are removed from
          this computer. This cannot be undone.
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
          <button type="button" onClick={() => void confirm()} className={cn(BUTTON, 'bg-danger text-white')}>
            Delete
          </button>
        </div>
      </DialogContent>
    </Dialog>
  )
}
