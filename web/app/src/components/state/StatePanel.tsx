import { wrapDeg } from '@/events'
import { useRun } from '@/store/hooks'
import { useMissionStore } from '@/store/mission'
import { DroneCamera } from './DroneCamera'
import { FlightRecorder } from './FlightRecorder'
import { Metric, type MetricTone } from './Metric'

function Metrics({ runId }: { runId: string }) {
  const latest = useRun(runId, (run) => run.telemetry.at(-1))
  const limits = useMissionStore((state) => state.mission.session?.limits)
  const droneLink = useMissionStore((state) => state.mission.links.pi_drone)

  const altitude = latest ? Math.round(latest.altitudeCm) : null
  const yaw = latest ? Math.round(wrapDeg(latest.yawDeg)) : null

  const batteryTone: MetricTone =
    !latest || !limits
      ? 'neutral'
      : latest.batteryPct <= limits.minBatteryPct
        ? 'danger'
        : latest.batteryPct <= limits.minBatteryPct + 10
          ? 'warn'
          : 'neutral'
  const linkTone: MetricTone =
    droneLink?.state === 'down' ? 'danger' : droneLink?.state === 'degraded' ? 'warn' : 'neutral'

  return (
    <div className="grid grid-cols-2 gap-x-4 gap-y-4 px-3">
      <Metric label="Altitude" value={altitude === null ? '—' : `${altitude} cm`} />
      <Metric label="Yaw" value={yaw === null ? '—' : `${yaw}°`} />
      <Metric
        label="Battery"
        value={latest ? `${latest.batteryPct}%` : '—'}
        note={batteryTone === 'danger' ? 'critical' : batteryTone === 'warn' ? 'low' : undefined}
        tone={batteryTone}
      />
      <Metric
        label="Link to drone"
        value={
          droneLink?.state === 'down' ? 'Lost' : droneLink?.latencyMs !== undefined ? `${droneLink.latencyMs} ms` : '—'
        }
        note={linkTone === 'warn' ? 'degraded' : undefined}
        tone={linkTone}
      />
    </div>
  )
}

/**
 * The live session panel: what the drone is doing right now. No title or header (the top bar's
 * toggle and the drone status popover already say what it is and what the drone is doing), just
 * sections 24 px apart. It follows the most recent run. The safety limit shows up where it
 * matters, as the red line on the altitude chart, not as a separate block.
 */
export function StatePanel() {
  const runId = useMissionStore((state) => state.mission.runOrder.at(-1))

  return (
    <div className="h-full space-y-6 overflow-y-auto px-4 pt-4 pb-6">
      <DroneCamera />
      {runId ? (
        <>
          <Metrics runId={runId} />
          <FlightRecorder runId={runId} />
        </>
      ) : (
        <p className="py-10 text-center text-text-secondary">No telemetry</p>
      )}
    </div>
  )
}
