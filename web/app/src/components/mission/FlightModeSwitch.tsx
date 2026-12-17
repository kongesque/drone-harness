import { Drone, Monitor } from 'lucide-react'
import { RadioGroup } from 'radix-ui'
import type { ComponentType } from 'react'
import type { Mode } from '@/events'
import { cn } from '@/lib/utils'
import { useDroneSwitchStore } from '@/store/droneSwitch'
import { useLayoutStore } from '@/store/layout'

const OPTIONS: readonly { value: Mode; label: string; Icon: ComponentType<{ className?: string }> }[] = [
  { value: 'real', label: 'Drone', Icon: Drone },
  { value: 'sim', label: 'Simulator', Icon: Monitor },
]

/**
 * "Drone | Simulator": where the next run flies. It lives in the start box, next to the plus
 * button, shows what the flight server is flying, and switches it. Two equal halves and one pill
 * of soft glass (a translucent fill with a soft top edge) that slides smoothly to the chosen side,
 * with no bounce. Both sides look the same when chosen: the in-run SIM or REAL chip is what marks
 * a real flight.
 */
export function FlightModeSwitch({ className }: { className?: string }) {
  const flightMode = useLayoutStore((state) => state.flightMode)
  const choose = useDroneSwitchStore((state) => state.choose)

  return (
    <RadioGroup.Root
      value={flightMode}
      onValueChange={(value) => void choose(value as Mode)}
      aria-label="Where the drone flies"
      orientation="horizontal"
      className={cn(
        'relative grid h-8 w-fit grid-cols-2 items-center rounded-full bg-background p-0.5 ring-[0.5px] ring-border',
        className,
      )}
    >
      <span
        aria-hidden
        className={cn(
          'pointer-events-none absolute inset-y-0.5 left-0.5 w-[calc(50%-2px)] rounded-full bg-foreground/[0.09]',
          'shadow-[inset_0_1px_0_rgb(255_255_255/0.35),0_1px_2px_rgb(0_0_0/0.13)] dark:shadow-[inset_0_1px_0_rgb(255_255_255/0.14),inset_0_-1px_0_rgb(255_255_255/0.03),0_1px_4px_rgb(0_0_0/0.35)]',
          'will-change-transform transition-[translate] duration-300 ease-soft motion-reduce:transition-none',
          flightMode === 'sim' ? 'translate-x-full' : 'translate-x-0',
        )}
      />
      {OPTIONS.map(({ value, label, Icon }) => (
        <RadioGroup.Item
          key={value}
          value={value}
          className="relative z-10 flex h-7 items-center justify-center gap-1.5 rounded-full px-2 text-xs sm:px-2.5 text-text-secondary transition-colors duration-300 ease-soft outline-none hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring data-[state=checked]:text-foreground"
        >
          {/* The labels say it alone on a phone, where the icons would crush them. */}
          <Icon className="size-3.5 max-sm:hidden" aria-hidden />
          {label}
        </RadioGroup.Item>
      ))}
    </RadioGroup.Root>
  )
}
