import { RadioGroup } from 'radix-ui'
import type { ComponentType } from 'react'
import { cn } from '@/lib/utils'

/**
 * A choice of two, side by side. Two equal halves and one pill of soft glass (a translucent fill
 * with a soft top edge) that slides smoothly to the chosen side, with no bounce. Both sides look the
 * same when chosen.
 */
export function Segmented<T extends string>({
  label,
  options,
  value,
  onChange,
  disabled,
  small,
  className,
}: {
  label: string
  options: readonly { value: T; label: string; Icon?: ComponentType<{ className?: string }> }[]
  value: T
  onChange: (value: T) => void
  disabled?: boolean
  /** 24 px segments, for a caption line. */
  small?: boolean
  className?: string
}) {
  return (
    <RadioGroup.Root
      value={value}
      onValueChange={(next) => onChange(next as T)}
      aria-label={label}
      disabled={disabled}
      orientation="horizontal"
      className={cn(
        'relative grid h-8 w-fit grid-cols-2 items-center rounded-full bg-background p-0.5 ring-[0.5px] ring-border data-[disabled]:opacity-50',
        small && 'h-7',
        className,
      )}
    >
      <span
        aria-hidden
        className={cn(
          'pointer-events-none absolute inset-y-0.5 left-0.5 w-[calc(50%-2px)] rounded-full bg-foreground/[0.09]',
          'shadow-[inset_0_1px_0_rgb(255_255_255/0.35),0_1px_2px_rgb(0_0_0/0.13)] dark:shadow-[inset_0_1px_0_rgb(255_255_255/0.14),inset_0_-1px_0_rgb(255_255_255/0.03),0_1px_4px_rgb(0_0_0/0.35)]',
          'will-change-transform transition-[translate] duration-300 ease-soft motion-reduce:transition-none',
          value === options[1]?.value ? 'translate-x-full' : 'translate-x-0',
        )}
      />
      {options.map(({ value, label, Icon }) => (
        <RadioGroup.Item
          key={value}
          value={value}
          className={cn(
            'relative z-10 flex h-7 items-center justify-center gap-1.5 rounded-full px-2 text-xs sm:px-2.5 text-text-secondary transition-colors duration-300 ease-soft outline-none hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring data-[state=checked]:text-foreground',
            small && 'h-6',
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
