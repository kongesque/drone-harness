import { Drone } from 'lucide-react'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import type { LinkState } from '@/events'
import { FLIGHT_STATE_LABEL, droneStatus, type DroneTone } from '@/lib/status'
import { cn } from '@/lib/utils'
import { useMissionStore } from '@/store/mission'

const DOT: Record<DroneTone, string> = {
  ok: 'bg-ok',
  warn: 'bg-warn',
  danger: 'bg-danger',
  unknown: 'bg-neutral-500',
}

const LINK_DOT: Record<LinkState, string> = { ok: 'bg-ok', degraded: 'bg-warn', down: 'bg-danger' }

function LinkRow({ label, link }: { label: string; link?: { state: LinkState; latencyMs?: number } }) {
  return (
    <div className="flex items-center justify-between gap-4">
      <span className="text-text-secondary">{label}</span>
      <span className="flex items-center gap-2 tabular-nums">
        <span className={cn('size-2 rounded-full', link ? LINK_DOT[link.state] : 'bg-neutral-500')} aria-hidden />
        {link ? (link.latencyMs !== undefined ? `${link.latencyMs} ms` : link.state) : 'no data'}
      </span>
    </div>
  )
}

/**
 * The drone at a glance: an icon with a status dot. Click for the link strip (Mac to Pi,
 * Pi to drone, Pi to LLM), battery, and the hardware stop button.
 */
export function DroneStatus() {
  const tone = useMissionStore((state) => droneStatus(state.mission).tone)
  const label = useMissionStore((state) => droneStatus(state.mission).label)
  const links = useMissionStore((state) => state.mission.links)
  const mode = useMissionStore((state) => state.mission.session?.mode)
  const stopButton = useMissionStore((state) => state.mission.preflight.stop_button)
  const latest = useMissionStore((state) => {
    const runId = state.mission.runOrder.at(-1)
    return runId ? state.mission.runs[runId]?.telemetry.at(-1) : undefined
  })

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

      <PopoverContent align="start" className="w-80 space-y-3 text-sm">
        <div className="flex items-center justify-between">
          <p className="flex items-center gap-2 font-medium">
            <span className={cn('size-2 rounded-full', DOT[tone])} aria-hidden />
            {label}
          </p>
          {mode && <span className="text-xs text-muted-foreground">{mode === 'sim' ? 'Simulation' : 'Real drone'}</span>}
        </div>

        <div className="space-y-1.5 border-t-[0.5px] border-border pt-3">
          <p className="text-xs text-muted-foreground">Connection</p>
          <LinkRow label="Mac ↔ Pi" link={links.ui_pi} />
          <LinkRow label="Pi ↔ Drone" link={links.pi_drone} />
          <LinkRow label="Pi ↔ LLM" link={links.pi_llm} />
        </div>

        <div className="space-y-1.5 border-t-[0.5px] border-border pt-3">
          <p className="text-xs text-muted-foreground">Drone</p>
          <div className="flex justify-between">
            <span className="text-text-secondary">Battery</span>
            <span className="tabular-nums">{latest ? `${latest.batteryPct}%` : '—'}</span>
          </div>
          <div className="flex justify-between">
            <span className="text-text-secondary">Flight state</span>
            <span>{latest ? FLIGHT_STATE_LABEL[latest.flightState] : '—'}</span>
          </div>
          <div className="flex justify-between gap-4">
            <span className="text-text-secondary">Stop button</span>
            <span className="text-right">{stopButton?.detail ?? 'not checked'}</span>
          </div>
        </div>
      </PopoverContent>
    </Popover>
  )
}
