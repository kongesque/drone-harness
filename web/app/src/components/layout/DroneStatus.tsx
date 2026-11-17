import { Drone } from 'lucide-react'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { droneStatus, type DroneTone } from '@/lib/status'
import { cn } from '@/lib/utils'
import { useLiveStore } from '@/store/live'
import { useMissionStore } from '@/store/mission'

const DOT: Record<DroneTone, string> = {
  ok: 'bg-ok',
  warn: 'bg-warn',
  danger: 'bg-danger',
  unknown: 'bg-neutral-500',
}

const NAME = { sim: 'Simulated TT', real: 'RoboMaster TT' } as const

/**
 * The drone at a glance: an icon with a status dot. Click for a small card: the drone's name, its
 * status with the same dot, and one sentence on what that means.
 */
export function DroneStatus() {
  const reportedTone = useMissionStore((state) => droneStatus(state.mission).tone)
  const reportedLabel = useMissionStore((state) => droneStatus(state.mission).label)
  // A lost link to the flight server outranks what it last reported: stop requests cannot get through.
  const live = useLiveStore((state) => state.active)
  const link = useLiveStore((state) => state.status)
  const lost = live && (link === 'reconnecting' || link === 'closed')
  const tone: DroneTone = lost ? 'danger' : reportedTone
  const label = lost
    ? link === 'closed'
      ? 'Disconnected from the flight server'
      : 'Reconnecting to the flight server'
    : reportedLabel
  const mode = useMissionStore((state) => state.mission.session?.mode)
  const name = mode ? NAME[mode] : 'No drone'
  const detail = lost
    ? 'Stop requests cannot reach the drone until the flight server is back.'
    : mode === 'sim'
      ? "The flight server's built-in simulator. The same commands fly the real drone."
      : mode === 'real'
        ? 'Commands go to the RoboMaster TT over its Wi-Fi. Keep the flight area clear.'
        : 'Start the flight server to fly the simulator or the drone.'

  return (
    <Popover>
      <Tooltip>
        <TooltipTrigger asChild>
          <PopoverTrigger asChild>
            <button
              type="button"
              aria-label={`Drone status: ${label}`}
              className="relative grid size-9 shrink-0 place-items-center rounded-lg text-text-secondary transition-colors duration-[120ms] ease-out hover:bg-accent hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none data-[state=open]:bg-accent"
            >
              <Drone className="size-5" aria-hidden />
              <span
                className={cn(
                  // Solid fill plus a canvas-colored ring: the dot sits cleanly on the rotor, nothing shows through.
                  'absolute top-1.5 right-1.5 size-1.5 rounded-full ring-2 ring-background transition-colors duration-200',
                  DOT[tone],
                )}
                aria-hidden
              />
            </button>
          </PopoverTrigger>
        </TooltipTrigger>
        <TooltipContent>{label}</TooltipContent>
      </Tooltip>

      <PopoverContent align="start" sideOffset={6} className="w-72 p-4 text-sm">
        <p className="font-medium">{name}</p>
        <div className="mt-1.5 grid grid-cols-[auto_1fr] items-baseline gap-x-2">
          <span className={cn('size-2 translate-y-[-1px] rounded-full', DOT[tone])} aria-hidden />
          <p className="text-text-secondary">{label}</p>
          <p className="col-start-2 text-text-secondary">{detail}</p>
        </div>
      </PopoverContent>
    </Popover>
  )
}
