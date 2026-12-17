import { useEffect, useRef, useState, type ComponentProps, type KeyboardEvent, type ReactNode } from 'react'
import { Pencil, Trash2 } from 'lucide-react'
import type { SendResult } from '@/commands/channel'
import { Button } from '@/components/ui/button'
import { Dialog, DialogClose, DialogContent, DialogTitle } from '@/components/ui/dialog'
import { DropdownMenuContent, DropdownMenuItem, DropdownMenuSeparator } from '@/components/ui/dropdown-menu'
import { DIALOG_SURFACE } from '@/components/ui/surface'
import { cn } from '@/lib/utils'
import type { ChatSummary } from '@/sources/chats'
import { useChatsStore } from '@/store/chats'
import { goHome } from '@/store/navigation'

/**
 * What a saved mission's options menu does, shared by the sidebar's ⋯ button and the top bar's
 * chevron: Rename, which edits the name in place, and Delete, which asks first.
 */

/**
 * The menu's content. Choosing an item keeps focus from returning to the trigger, so the rename
 * field or dialog gets it.
 */
export function MissionMenuContent({
  onRename,
  onDelete,
  className,
  ...props
}: {
  onRename: () => void
  onDelete: () => void
} & Omit<ComponentProps<typeof DropdownMenuContent>, 'onCloseAutoFocus'>) {
  const keepFocus = useRef(false)
  const choose = (action: () => void) => {
    keepFocus.current = true
    action()
  }

  return (
    <DropdownMenuContent
      className={cn('w-48', className)}
      onCloseAutoFocus={(event) => {
        if (keepFocus.current) event.preventDefault()
        keepFocus.current = false
      }}
      {...props}
    >
      <DropdownMenuItem onSelect={() => choose(onRename)}>
        <Pencil aria-hidden />
        Rename
      </DropdownMenuItem>
      <DropdownMenuSeparator />
      <DropdownMenuItem
        onSelect={() => choose(onDelete)}
        className="text-danger focus:text-danger [&_svg]:text-danger"
      >
        <Trash2 aria-hidden />
        Delete
      </DropdownMenuItem>
    </DropdownMenuContent>
  )
}

/**
 * How the top bar's name looks while it is renamed: the name's own box, with a thin 1 px
 * outline. No border or fill of its own, so the letters stay exactly where they were; the
 * outline is a ring, which takes no space.
 */
export const RENAME_FIELD =
  'h-9 rounded-row border-0 bg-transparent ring-1 ring-foreground/30 focus-visible:ring-1 focus-visible:ring-foreground/30'

/** The name, editable in place. Enter or leaving the field saves; Esc cancels (and is not a Hold). */
export function RenameField({
  title,
  onDone,
  onCancel,
  className,
  fit,
}: {
  title: string
  onDone: (title: string) => void
  onCancel: () => void
  className?: string
  /**
   * Grow and shrink with the text, up to the frame's maximum width, instead of filling the space.
   * The value is the class names for that frame (its limits).
   */
  fit?: string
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

  // The caller sets the height and corners: 28 px with 6 px corners 4 px inside a sidebar row,
  // 36 px with the 10 px row radius on its own.
  const look = cn(
    'min-w-0 border-[0.5px] border-border-strong bg-background px-2 text-sm outline-none focus-visible:ring-2 focus-visible:ring-ring',
    className,
  )
  const input = (
    <input
      ref={field}
      value={value}
      maxLength={80}
      aria-label="Mission name"
      onChange={(event) => setValue(event.target.value)}
      onKeyDown={onKeyDown}
      onBlur={() => finish(true)}
      // A text field is about 20 characters wide by default; size 1 lets the copy below set it.
      size={fit ? 1 : undefined}
      className={cn(look, fit && 'col-start-1 row-start-1 w-full')}
    />
  )
  if (!fit) return input
  // An invisible copy of the text, with the same font and padding, sets the width; the field
  // sits on top of it in the same grid cell.
  return (
    <span data-renaming className={cn('inline-grid min-w-0', fit)}>
      <span aria-hidden className={cn(look, 'invisible col-start-1 row-start-1 overflow-hidden whitespace-pre')}>
        {value || ' '}
      </span>
      {input}
    </span>
  )
}

/** A delete that cannot be undone: it asks first, and says why when the server declines. */
function ConfirmDeleteDialog({
  title,
  action,
  open,
  onOpenChange,
  onConfirm,
  onDeleted,
  children,
}: {
  title: string
  /** The confirm button's words. */
  action: string
  open: boolean
  onOpenChange: (open: boolean) => void
  onConfirm: () => Promise<SendResult>
  /** Called after the server deleted it, so an open view can move away. */
  onDeleted: () => void
  /** What will be removed. */
  children: ReactNode
}) {
  const [reason, setReason] = useState<string | null>(null)

  const confirm = async () => {
    const result = await onConfirm()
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
      <DialogContent className={cn(DIALOG_SURFACE, 'w-[min(26rem,calc(100vw-2rem))] bg-popover p-6')}>
        <DialogTitle className="text-lg font-medium">{title}</DialogTitle>
        <p className="mt-2 text-sm text-text-secondary">{children}</p>
        {reason && (
          <p role="status" className="mt-3 text-sm text-danger">
            {reason}
          </p>
        )}
        <div className="mt-6 flex justify-end gap-2">
          <DialogClose asChild>
            <Button variant="secondary">Cancel</Button>
          </DialogClose>
          <Button variant="danger" onClick={() => void confirm()}>
            {action}
          </Button>
        </div>
      </DialogContent>
    </Dialog>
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
  onDeleted: () => void
}) {
  const remove = useChatsStore((state) => state.remove)
  return (
    <ConfirmDeleteDialog
      title="Delete this mission?"
      action="Delete"
      open={open}
      onOpenChange={onOpenChange}
      onConfirm={() => remove(chat.id)}
      onDeleted={onDeleted}
    >
      “{chat.title}” and its {chat.runs === 1 ? 'run' : `${chat.runs} runs`}, with the flight data, are removed from
      this computer. This cannot be undone.
    </ConfirmDeleteDialog>
  )
}

/** The same question for every saved mission at once. Whatever was on screen is gone afterwards. */
export function DeleteAllMissionsDialog({
  open,
  onOpenChange,
}: {
  open: boolean
  onOpenChange: (open: boolean) => void
}) {
  const removeAll = useChatsStore((state) => state.removeAll)
  return (
    <ConfirmDeleteDialog
      title="Delete all missions?"
      action="Delete all"
      open={open}
      onOpenChange={onOpenChange}
      onConfirm={removeAll}
      onDeleted={goHome}
    >
      Every saved mission, with its runs and flight data, is removed from this computer. This cannot be undone.
    </ConfirmDeleteDialog>
  )
}
