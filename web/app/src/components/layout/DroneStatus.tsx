import { useRef, useState } from 'react'
import { Drone } from 'lucide-react'
import { buttonVariants } from '@/components/ui/button'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { HOVER_TRANSITION } from '@/components/ui/surface'
import { useDroneStatus } from '@/hooks/useDroneStatus'
import type { DroneTone } from '@/lib/status'
import { cn } from '@/lib/utils'
import { useLayoutStore } from '@/store/layout'
import { useMissionStore } from '@/store/mission'

const DOT: Record<DroneTone, string> = {
  ok: 'bg-ok',
  warn: 'bg-warn',
  danger: 'bg-danger',
  unknown: 'bg-muted-foreground',
}

const NAME = { sim: 'Simulated TT', real: 'RoboMaster TT' } as const
/** The word on the button, the same as on the Drone | Simulator switch. */
const SHORT = { sim: 'Simulator', real: 'Drone' } as const

/** How long the pointer may leave the icon for the card on its way to the card, before it closes. */
const CLOSE_DELAY_MS = 120

/**
 * The drone at a glance: an icon with a status dot, and which one flies. Hover it (or focus it, or tap it) for a small
 * card: the drone's name, its status with the same dot, and one sentence on what that means. The
 * card stays open while the pointer is over the icon or the card.
 */
export function DroneStatus() {
  const { tone, label, lost } = useDroneStatus()
  const [open, setOpen] = useState(false)
  const closeTimer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined)
  const show = () => {
    clearTimeout(closeTimer.current)
    setOpen(true)
  }
  const hide = () => {
    clearTimeout(closeTimer.current)
    closeTimer.current = setTimeout(() => setOpen(false), CLOSE_DELAY_MS)
  }
  const openSettings = useLayoutStore((state) => state.openSettings)
  const mode = useMissionStore((state) => state.mission.session?.mode)
  const linkDown = useMissionStore((state) => state.mission.links.pi_drone?.state === 'down')
  const stopped = useMissionStore((state) => state.mission.safety.state !== 'normal')
  const name = mode ? NAME[mode] : 'No drone'
  const detail = lost
    ? 'Stop requests cannot reach the drone until the flight server is back.'
    : mode === 'sim'
      ? "The flight server's built-in simulator. The same commands fly the real drone."
      : mode === 'real'
        ? 'Commands go to the RoboMaster TT over its Wi-Fi. Keep the flight area clear.'
        : 'Start the flight server to fly the simulator or the drone.'

  return (
    <>
      <Popover open={open} onOpenChange={setOpen}>
        <PopoverTrigger asChild>
          <button
            type="button"
            aria-label={`${mode === 'sim' ? 'Simulator. ' : ''}Drone status: ${label}`}
            onPointerEnter={(event) => event.pointerType === 'mouse' && show()}
            onPointerLeave={(event) => event.pointerType === 'mouse' && hide()}
            className={cn(
              buttonVariants({ variant: 'ghost' }),
              // While its card is open the card itself shows where focus is, so the outline would only add weight.
              'group/status h-9 gap-2 px-2.5 text-xs font-normal data-[state=open]:bg-accent data-[state=open]:text-foreground data-[state=open]:outline-none',
            )}
          >
            <span className="relative grid">
              <Drone className="size-5 stroke-[1.6]" aria-hidden />
              <span
                className={cn(
                  // Solid fill plus a ring in the color behind it: the dot sits cleanly on the rotor, nothing
                  // shows through, and no dark halo appears once the button has its hover or open fill.
                  'absolute -top-0.5 -right-0.5 size-1.5 rounded-full ring-2 ring-background transition-[background-color,box-shadow] duration-[120ms] ease-out group-hover/status:ring-accent-solid group-data-[state=open]/status:ring-accent-solid',
                  DOT[tone],
                )}
                aria-hidden
              />
            </span>
            {mode && <span className="max-sm:hidden">{SHORT[mode]}</span>}
            {/* A phone has less room, and gives it to a lost link or a stop when there is one. */}
            {mode && !linkDown && !stopped && <span className="sm:hidden">{mode === 'sim' ? 'Sim' : 'Drone'}</span>}
          </button>
        </PopoverTrigger>

        <PopoverContent
          align="start"
          className="w-72 gap-0 overflow-hidden"
          onPointerEnter={show}
          onPointerLeave={hide}
          onOpenAutoFocus={(event) => event.preventDefault()}
        >
          {/* Three tiers: the drone, its status (a dot and a word, the thing you came to read), and
              one quieter sentence on what that means, set apart by space rather than a rule. */}
          <p className="font-medium">{name}</p>
          <p className="mt-1 flex items-start gap-2">
            {/* Centered on the first line (22 px), so a status that wraps keeps its dot at the top. */}
            <span className={cn('mt-[7px] size-2 shrink-0 rounded-full', DOT[tone])} aria-hidden />
            {label}
          </p>
          <p className="mt-3 text-xs leading-5 text-muted-foreground">{detail}</p>
          {/* Set apart by a rule, like the connector card this follows: the way on to the Drone page. */}
          <button
            type="button"
            onClick={() => {
              setOpen(false)
              openSettings('drone')
            }}
            className={cn(
              '-mx-4 mt-4 -mb-4 flex h-10 w-[calc(100%+2rem)] items-center border-t-[0.5px] border-border px-4 text-left hover:bg-accent focus-visible:bg-accent focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring focus-visible:outline-none',
              HOVER_TRANSITION,
            )}
          >
            Manage drone
          </button>
        </PopoverContent>
      </Popover>
      {/* The one state worth words: without the drone nothing flies. */}
      {linkDown && <span className="text-xs whitespace-nowrap text-danger">Not connected</span>}
    </>
  )
}
