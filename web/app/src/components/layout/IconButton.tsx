import type { ComponentProps } from 'react'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { cn } from '@/lib/utils'

interface IconButtonProps extends Omit<ComponentProps<'button'>, 'aria-label'> {
  /** Accessible name and tooltip text. */
  label: string
  /** Shown as a key hint in the tooltip, for example "⌘B". */
  shortcut?: string
  /** For toggles: whether the thing it controls is on. */
  pressed?: boolean
}

/** A quiet square icon button with a tooltip, as used in the top bar. */
export function IconButton({ label, shortcut, pressed, className, children, ...props }: IconButtonProps) {
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <button
          type="button"
          aria-label={label}
          aria-pressed={pressed}
          className={cn(
            'grid size-9 shrink-0 place-items-center rounded-lg text-text-secondary transition-colors duration-[120ms] ease-out hover:bg-accent hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none [&_svg]:size-5',
            pressed && 'text-foreground',
            className,
          )}
          {...props}
        >
          {children}
        </button>
      </TooltipTrigger>
      <TooltipContent>
        {label}
        {shortcut && (
          <kbd className="rounded bg-muted px-1.5 py-0.5 font-sans text-xs text-text-secondary">
            {shortcut}
          </kbd>
        )}
      </TooltipContent>
    </Tooltip>
  )
}
