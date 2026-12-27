import { cn } from '@/lib/utils'

/** Something the vision model sees. `box` is left, top, right, bottom, each from 0 to 1 across the picture. */
export interface Sight {
  name: string
  confidence: number
  box: [number, number, number, number]
}

const percent = (value: number) => `${value * 100}%`

/** A box with its name, and how far off it is if that is known, drawn over a picture that fills its
 * positioned parent. `wrong`: not the one asked for. `named`: with its name. A small picture has no room for that, and its box
 * goes around the thing, not over it. */
export function SightBox({ sight, wanted = false, wrong = false, distance, named = true }: { sight: Sight; wanted?: boolean; wrong?: boolean; distance?: string; named?: boolean }) {
  const [left, top, right, bottom] = sight.box
  return (
    <span
      className={cn('absolute rounded-xs', named ? 'border-2' : '-m-[3px] box-content border-2 p-px', wrong ? 'border-warn' : wanted ? 'border-ok' : 'border-white/80')}
      style={{ left: percent(left), top: percent(top), width: percent(right - left), height: percent(bottom - top) }}
    >
      {named && <span
        className={cn(
          // Inside the box at the top edge of the picture, where there is no room above it.
          'absolute px-1 text-xs leading-4 font-medium whitespace-nowrap tabular-nums',
          left > 0.7 ? '-right-0.5' : '-left-0.5',
          top < 0.08 ? 'top-0' : 'bottom-full',
          wrong ? 'bg-warn text-background' : wanted ? 'bg-ok text-background' : 'bg-white/80 text-black',
        )}
      >
        {sight.name} {Math.round(sight.confidence * 100)}%{distance && ` · ${distance}`}
      </span>}
    </span>
  )
}
