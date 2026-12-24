import { useMemo } from 'react'
import { currentLimits, type Marker, type TaskState, type TelemetryPoint, type TruthPoint } from '@/events'
import { decimate, linePath, niceTicks, paddedDomain, scaleLinear, timeTicks } from '@/lib/chart'
import { taskNumber } from '@/lib/labels'
import { useRun } from '@/store/hooks'
import { useMissionStore } from '@/store/mission'

/**
 * Altitude and yaw against time, drawn as plain SVG. Each chart shows what the agent sees
 * (telemetry), the simulator's ground truth when there is one, the verifier's target band for
 * each task, and markers for commands, injected faults, and verification results. A stalled
 * line after a command, or a line that stops short of its band, is the failure made visible.
 */

const W = 360
const H = 112
const MARGIN = { top: 14, right: 12, bottom: 24, left: 36 }
const MAX_POINTS = 400

type Kind = 'altitude' | 'yaw'

interface ChartProps {
  kind: Kind
  startedAt: number
  telemetry: readonly TelemetryPoint[]
  truth: readonly TruthPoint[]
  markers: readonly Marker[]
  tasks: Record<string, TaskState>
  order: readonly string[]
  limitCm: number | undefined
}

interface Band {
  key: string
  from: number
  to: number
  target: number
  tolerance: number
  deviated: boolean
}

function bandsFor(kind: Kind, tasks: Record<string, TaskState>, order: readonly string[], lastT: number): Band[] {
  const bands: Band[] = []
  for (const id of order) {
    const task = tasks[id]
    const expected = task?.expected
    if (!expected || task.startedAt === undefined) continue
    if (kind === 'altitude' && expected.metric === 'altitude_cm') {
      bands.push({
        key: id,
        from: task.startedAt,
        to: task.finishedAt ?? lastT,
        target: expected.target,
        tolerance: expected.tolerance,
        deviated: task.status === 'deviated',
      })
    }
    if (kind === 'yaw' && expected.metric === 'yaw_delta_deg') {
      bands.push({
        key: id,
        from: task.startedAt,
        to: task.finishedAt ?? lastT,
        target: (expected.baseline ?? 0) + expected.target,
        tolerance: expected.tolerance,
        deviated: task.status === 'deviated',
      })
    }
  }
  return bands
}

type Sample = { altitudeCm: number; yawDeg: number }
const READ: Record<Kind, (sample: Sample) => number> = {
  altitude: (sample) => sample.altitudeCm,
  yaw: (sample) => sample.yawDeg,
}

function Chart({ kind, startedAt, telemetry, truth, markers, tasks, order, limitCm }: ChartProps) {
  const read = READ[kind]

  const geometry = useMemo(() => {
    const lastT = telemetry.at(-1)?.t ?? startedAt
    const end = Math.max(lastT, startedAt + 10_000)
    const x = scaleLinear([startedAt, end], [MARGIN.left, W - MARGIN.right])
    const bands = bandsFor(kind, tasks, order, lastT)

    const values = [...telemetry.map(read), ...truth.map(read)]
    const targets = bands.flatMap((b) => [b.target - b.tolerance, b.target + b.tolerance])
    const domain =
      kind === 'altitude'
        ? paddedDomain(values, { minSpan: 60, padding: 6, include: [0, limitCm ?? 0, ...targets], clampLow: 0 })
        : paddedDomain(values, { minSpan: 60, padding: 8, include: [0, ...targets] })
    const y = scaleLinear(domain, [H - MARGIN.bottom, MARGIN.top])

    const toPath = (points: readonly (TelemetryPoint | TruthPoint)[]) =>
      linePath(decimate(points, MAX_POINTS).map((p) => [x(p.t), y(read(p))] as const))

    return {
      end,
      x,
      y,
      domain,
      bands,
      lastT,
      telemetryPath: toPath(telemetry),
      truthPath: toPath(truth),
      xTicks: timeTicks(end - startedAt, 5),
      yTicks: niceTicks(domain, 4, kind === 'yaw' ? [15, 30, 45, 90, 180] : undefined),
    }
  }, [kind, read, startedAt, telemetry, truth, tasks, order, limitCm])

  const { x, y, bands, lastT, telemetryPath, truthPath, xTicks, yTicks, end } = geometry
  const last = telemetry.at(-1)
  const unit = kind === 'altitude' ? ' cm' : '°'
  const title = kind === 'altitude' ? 'Altitude' : 'Yaw'
  const heading = kind === 'altitude' ? 'Altitude (cm)' : 'Yaw (°)'
  const baseline = H - MARGIN.bottom

  return (
    <div>
      <p className="pb-1 text-xs text-muted-foreground">{heading}</p>
      <svg
        viewBox={`0 0 ${W} ${H}`}
        className="h-auto w-full"
        role="img"
        aria-label={`${title} over time${last ? `, now ${Math.round(read(last))}${unit}` : ''}`}
      >
        {/* grid and axes */}
        {yTicks.map((tick) => (
          <g key={tick}>
            <line
              x1={MARGIN.left}
              x2={W - MARGIN.right}
              y1={y(tick)}
              y2={y(tick)}
              className="stroke-border"
              strokeWidth={0.5}
            />
            <text x={MARGIN.left - 6} y={y(tick) + 4} textAnchor="end" className="fill-muted-foreground text-xs tabular-nums">
              {tick}
            </text>
          </g>
        ))}
        {xTicks.map((tick) => (
          <text
            key={tick}
            x={x(startedAt + tick)}
            y={H - 6}
            textAnchor="middle"
            className="fill-muted-foreground text-xs tabular-nums"
          >
            {`${tick / 1000}s`}
          </text>
        ))}

        {/* verifier target bands */}
        {bands.map((band) => {
          const top = y(band.target + band.tolerance)
          const bottom = y(band.target - band.tolerance)
          const left = x(Math.max(band.from, startedAt))
          const right = x(Math.min(Math.max(band.to, band.from + 300), end))
          return (
            <g key={band.key}>
              <rect
                x={left}
                y={top}
                width={Math.max(2, right - left)}
                height={Math.max(2, bottom - top)}
                className={band.deviated ? 'fill-warn/15' : 'fill-foreground/10'}
              >
                <title>{`Task ${taskNumber(band.key)}: target ${Math.round(band.target)} ± ${band.tolerance}`}</title>
              </rect>
              <line
                x1={left}
                x2={Math.max(left + 2, right)}
                y1={y(band.target)}
                y2={y(band.target)}
                className={band.deviated ? 'stroke-warn/60' : 'stroke-muted-foreground/60'}
                strokeWidth={0.75}
                strokeDasharray="3 3"
              />
            </g>
          )
        })}

        {/* altitude limit */}
        {kind === 'altitude' && limitCm !== undefined && (
          <g>
            <line
              x1={MARGIN.left}
              x2={W - MARGIN.right}
              y1={y(limitCm)}
              y2={y(limitCm)}
              className="stroke-danger/60"
              strokeWidth={0.75}
              strokeDasharray="4 3"
            />
            <text x={W - MARGIN.right} y={y(limitCm) - 3} textAnchor="end" className="fill-danger/80 text-xs">
              limit
            </text>
          </g>
        )}

        {/* command and fault markers */}
        {markers
          .filter((m) => m.kind !== 'verify' && m.t >= startedAt)
          .map((m, index) => (
            <line
              key={`${m.kind}-${m.t}-${index}`}
              x1={x(m.t)}
              x2={x(m.t)}
              y1={MARGIN.top}
              y2={baseline}
              className={m.kind === 'fault' ? 'stroke-warn' : 'stroke-border-strong'}
              strokeWidth={m.kind === 'fault' ? 1.25 : 0.75}
              strokeDasharray={m.kind === 'fault' ? undefined : '2 3'}
            >
              <title>{m.kind === 'fault' ? `Fault: ${m.label}` : `Command: ${m.label}`}</title>
            </line>
          ))}

        {/* ground truth (simulator only) and telemetry */}
        {truthPath && (
          <path d={truthPath} fill="none" className="stroke-text-secondary" strokeWidth={1.25} strokeDasharray="3 3" />
        )}
        {telemetryPath && (
          <path d={telemetryPath} fill="none" className="stroke-foreground" strokeWidth={1.5} strokeLinejoin="round" />
        )}

        {/* verification results on the time axis */}
        {markers
          .filter((m) => m.kind === 'verify' && m.t >= startedAt && m.label !== 'unverified')
          .map((m, index) => (
            <circle
              key={`v-${m.t}-${index}`}
              cx={x(m.t)}
              cy={baseline}
              r={3}
              className={m.ok ? 'fill-muted-foreground' : 'fill-warn'}
            >
              <title>{`Task ${taskNumber(m.taskId)}: ${m.label}`}</title>
            </circle>
          ))}

        {last && lastT >= startedAt && (
          <circle cx={x(last.t)} cy={y(read(last))} r={3} className="fill-foreground stroke-background" strokeWidth={1.5} />
        )}
      </svg>
    </div>
  )
}

function Legend({ hasTruth }: { hasTruth: boolean }) {
  return (
    <ul className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted-foreground">
      <li className="flex items-center gap-1.5">
        <span className="h-0.5 w-4 rounded-full bg-foreground" aria-hidden /> Telemetry
      </li>
      {hasTruth && (
        <li className="flex items-center gap-1.5">
          <span className="w-4 border-t border-dashed border-text-secondary" aria-hidden /> Ground truth
        </li>
      )}
      <li className="flex items-center gap-1.5">
        <span className="h-2.5 w-4 rounded-[2px] bg-foreground/15" aria-hidden /> Target
      </li>
    </ul>
  )
}

export function FlightRecorder({ runId }: { runId: string }) {
  const startedAt = useRun(runId, (run) => run.startedAt)
  const telemetry = useRun(runId, (run) => run.telemetry)
  const truth = useRun(runId, (run) => run.truth)
  const markers = useRun(runId, (run) => run.markers)
  const tasks = useRun(runId, (run) => run.tasks)
  const order = useRun(runId, (run) => run.taskOrder)
  const limitCm = useMissionStore((state) => currentLimits(state.mission)?.maxAltitudeCm)

  if (startedAt === undefined || !telemetry || !truth || !markers || !tasks || !order) return null

  const shared = { startedAt, telemetry, truth, markers, tasks, order, limitCm }
  return (
    <section aria-label="Flight recorder" className="space-y-4">
      {telemetry.length === 0 ? (
        <p className="text-xs text-muted-foreground">No flight telemetry yet</p>
      ) : (
        <>
          <Chart kind="altitude" {...shared} />
          <Chart kind="yaw" {...shared} />
          <Legend hasTruth={truth.length > 0} />
        </>
      )}
    </section>
  )
}
