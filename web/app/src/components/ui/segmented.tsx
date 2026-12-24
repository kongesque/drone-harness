import { RadioGroup } from 'radix-ui'
import type { ComponentType } from 'react'
import { cn } from '@/lib/utils'
import { FOCUS_RING, HOVER_TRANSITION } from './surface'

/**
 * A choice of two, side by side. Two equal halves and a flat pill that slides smoothly to the
 * chosen side, with no bounce. Both sides look the same when chosen.
 */
export function Segmented<T extends string>({
  label,
  options,
  value,
  onChange,
  className,
}: {
  label: string
  options: readonly { value: T; label: string; Icon?: ComponentType<{ className?: string }> }[]
  value: T
  onChange: (value: T) => void
  className?: string
}) {
  return (
    <RadioGroup.Root
      value={value}
      onValueChange={(next) => onChange(next as T)}
      aria-label={label}
      orientation="horizontal"
      className={cn(
        'relative grid h-8 w-fit grid-cols-2 items-center rounded-full bg-muted p-0.5 ring-[0.5px] ring-border dark:bg-background',
        className,
      )}
    >
      <span
        aria-hidden
        className={cn(
          'pointer-events-none absolute inset-y-0.5 left-0.5 w-[calc(50%-2px)] rounded-full bg-background ring-[0.5px] ring-border dark:bg-accent dark:ring-border-strong/50',
          'will-change-transform transition-[translate] duration-200 ease-soft motion-reduce:transition-none',
          value === options[1]?.value ? 'translate-x-full' : 'translate-x-0',
        )}
      />
      {options.map(({ value, label, Icon }) => (
        <RadioGroup.Item
          key={value}
          value={value}
          className={cn(
            'relative z-10 flex h-7 items-center justify-center gap-1.5 rounded-full px-2 text-xs text-text-secondary hover:text-foreground data-[state=checked]:text-foreground sm:px-2.5',
            HOVER_TRANSITION,
            FOCUS_RING,
          )}
        >
          {/* The labels say it alone on a phone, where the icons would crush them. */}
          {Icon && <Icon className="size-3.5 max-sm:hidden" aria-hidden />}
          {label}
        </RadioGroup.Item>
      ))}
    </RadioGroup.Root>
  )
}
