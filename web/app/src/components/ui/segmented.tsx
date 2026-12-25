import { RadioGroup } from 'radix-ui'
import { useLayoutEffect, useRef, useState, type ComponentType } from 'react'
import { cn } from '@/lib/utils'
import { FOCUS_RING, HOVER_TRANSITION } from './surface'

/**
 * A choice of two, side by side: a sunken track, and a raised pill that slides smoothly to the
 * chosen side, with no bounce. The pill sits 2 px inside the track and is as wide as its own label,
 * so it is measured. Both sides look the same when chosen.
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
  const root = useRef<HTMLDivElement>(null)
  // Nothing is drawn until the first measure, so the pill never slides in on load.
  const [pill, setPill] = useState<{ left: number; width: number } | null>(null)
  useLayoutEffect(() => {
    const track = root.current
    if (!track) return
    const measure = () => {
      const chosen = track.querySelector<HTMLElement>('[role=radio][data-state=checked]')
      setPill(chosen && { left: chosen.offsetLeft, width: chosen.offsetWidth })
    }
    measure()
    // The labels change width between a phone and a desktop.
    const observer = new ResizeObserver(measure)
    observer.observe(track)
    return () => observer.disconnect()
  }, [value])

  return (
    <RadioGroup.Root
      ref={root}
      value={value}
      onValueChange={(next) => onChange(next as T)}
      aria-label={label}
      orientation="horizontal"
      className={cn(
        'relative flex h-9 w-fit items-center rounded-full p-0.5 bg-[var(--track)] shadow-[var(--track-shadow)]',
        className,
      )}
    >
      {pill && (
        <span
          aria-hidden
          style={pill}
          className="pointer-events-none absolute inset-y-0.5 rounded-full bg-[var(--pill)] shadow-[var(--pill-shadow)] transition-[left,width] duration-200 ease-soft motion-reduce:transition-none"
        />
      )}
      {options.map(({ value, label, Icon }) => (
        <RadioGroup.Item
          key={value}
          value={value}
          className={cn(
            'relative z-10 flex h-8 items-center justify-center gap-1.5 rounded-full px-2.5 text-xs text-[var(--track-text)] hover:text-foreground data-[state=checked]:text-[var(--pill-text)] sm:pr-3.5 sm:text-[0.875rem]',
            HOVER_TRANSITION,
            FOCUS_RING,
          )}
        >
          {/* The labels say it alone on a phone, where the icons would crush them. */}
          {Icon && <Icon className="size-4 stroke-[1.75] max-sm:hidden" aria-hidden />}
          {label}
        </RadioGroup.Item>
      ))}
    </RadioGroup.Root>
  )
}
