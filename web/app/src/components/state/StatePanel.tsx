import type { ReactNode } from 'react'
import { currentLimits } from '@/events'
import { useDroneStatus } from '@/hooks/useDroneStatus'
import { FLIGHT_STATE_LABEL, missionPadValue } from '@/lib/status'
import { useRun } from '@/store/hooks'
import { useLayoutStore } from '@/store/layout'
import { useLiveStore } from '@/store/live'
import { useMissionStore } from '@/store/mission'
import { DroneCamera } from './DroneCamera'
import { FlightRecorder } from './FlightRecorder'
import { LiveDroneCamera } from './LiveDroneCamera'
import { Metric, type MetricTone } from './Metric'

/** How close a reading is to a ceiling: warn from 90 %, danger at the limit. */
function ceilingTone(value: number, limit: number | undefined): MetricTone {
  if (limit === undefined || limit <= 0) return 'neutral'
  return value >= limit ? 'danger' : value >= limit * 0.9 ? 'warn' : 'neutral'
}

const NEAR: Record<MetricTone, string | undefined> = { neutral: undefined, warn: 'near limit', danger: 'at limit' }

function Readings({ runId }: { runId: string }) {
  const latest = useRun(runId, (run) => run.telemetry.at(-1))
  const limits = useMissionStore((state) => currentLimits(state.mission))
  const droneLink = useMissionStore((state) => state.mission.links.pi_drone)

  const altitude = latest ? Math.round(latest.altitudeCm) : null
  const altitudeTone = altitude === null ? 'neutral' : ceilingTone(altitude, limits?.maxAltitudeCm)

  // The TT has no GPS: this is the server's estimate from completed moves, so a plain "from takeoff".
  const distance =
    latest?.forwardCm !== undefined && latest.rightCm !== undefined
      ? Math.round(Math.hypot(latest.forwardCm, latest.rightCm))
      : null
  const distanceTone = distance === null ? 'neutral' : ceilingTone(distance, limits?.maxRadiusCm)

  // The drone's battery now, which goes on changing after a run. A saved log has only its run's samples.
  // Without the flight server nothing is known about it.
  const reported = useMissionStore((state) => state.mission.battery)
  const { lost } = useDroneStatus()
  const battery = lost ? null : reported === undefined ? latest?.batteryPct : reported
  // Takeoff is allowed at the minimum itself.
  const batteryTone: MetricTone =
    typeof battery !== 'number' || !limits
      ? 'neutral'
      : battery < limits.minBatteryPct
        ? 'danger'
        : battery <= limits.minBatteryPct + 10
          ? 'warn'
          : 'neutral'
  const linkTone: MetricTone =
    droneLink?.state === 'down' ? 'danger' : droneLink?.state === 'degraded' ? 'warn' : 'neutral'
  // The simulator reports no link; a row of dashes would say nothing, so there is no row.
  const linkValue =
    droneLink?.state === 'down' ? 'Lost' : droneLink?.latencyMs !== undefined ? `${droneLink.latencyMs} ms` : undefined

  return (
    <dl>
      <Metric label="State" value={latest ? FLIGHT_STATE_LABEL[latest.flightState] : '—'} />
      <Metric
        label="Altitude"
        value={altitude === null ? '—' : limits ? `${altitude}` : `${altitude} cm`}
        limit={altitude !== null && limits ? `${limits.maxAltitudeCm} cm` : undefined}
        note={NEAR[altitudeTone]}
        tone={altitudeTone}
      />
      {distance !== null && (
        <Metric
          label="From takeoff"
          value={limits?.maxRadiusCm ? `${distance}` : `${distance} cm`}
          limit={limits?.maxRadiusCm ? `${limits.maxRadiusCm} cm` : undefined}
          note={NEAR[distanceTone]}
          tone={distanceTone}
        />
      )}
      <Metric
        label="Battery"
        value={typeof battery === 'number' ? `${battery}%` : '—'}
        limit={typeof battery === 'number' && limits ? `min ${limits.minBatteryPct}%` : undefined}
        note={batteryTone === 'danger' ? 'critical' : batteryTone === 'warn' ? 'low' : undefined}
        tone={batteryTone}
      />
      {limits?.missionPads && <Metric label="Mission pad" value={missionPadValue(latest?.missionPad)} />}
      {linkValue && (
        <Metric
          label="Link to drone"
          value={linkValue}
          note={linkTone === 'warn' ? 'degraded' : undefined}
          tone={linkTone}
        />
      )}
    </dl>
  )
}

/** The readings and the charts side by side in a wide panel, where the charts would grow too large. */
function Beside({ on, children }: { on: boolean; children: ReactNode }) {
  return on ? <div className="grid grid-cols-[1fr_20rem] items-start gap-10">{children}</div> : children
}

/**
 * The live session panel: what the drone is doing right now, and how far it is from its limits. No
 * title or header (the top bar's toggle and the drone status popover already say what it is), just
 * the picture, the readings and the charts. It follows the most recent run. The altitude limit
 * shows up where it matters, as the red line on the altitude chart, not as a separate block.
 *
 * `liveDrone`: the server flies the real drone, so its camera can be shown. With "Show live camera" off
 * nothing asks for it: every request keeps the drone's video running.
 */
export function StatePanel({ liveDrone }: { liveDrone: boolean }) {
  const showLiveCamera = useLayoutStore((state) => state.showLiveCamera)
  const wide = useLayoutStore((state) => state.roomWide)
  const runId = useMissionStore((state) => state.mission.runOrder.at(-1))
  // With no link to the drone there is no picture to ask for; say so instead of retrying every second.
  // A saved mission's log says nothing about the link now, so only the live stream counts.
  const live = useLiveStore((state) => state.active)
  const droneGone = useMissionStore((state) => live && state.mission.links.pi_drone?.state === 'down')
  return (
    <div className="scrollbar-quiet h-full space-y-4 overflow-y-auto px-4 py-4">
      {liveDrone && showLiveCamera ? (
        <LiveDroneCamera unavailable={droneGone ? 'Disconnected' : undefined} />
      ) : (
        <DroneCamera />
      )}
      {runId ? (
        <Beside on={wide}>
          <Readings runId={runId} />
          <FlightRecorder runId={runId} />
        </Beside>
      ) : (
        <p className="py-10 text-center text-text-secondary">No telemetry yet</p>
      )}
    </div>
  )
}
