import { useMemo } from 'react'
import { currentLimits, type Marker, type TaskState, type TelemetryPoint, type TruthPoint } from '@/events'
import { decimate, headingBand, linePath, niceTicks, paddedDomain, scaleLinear, splitAtWrap, timeTicks } from '@/lib/chart'
import { taskNumber } from '@/lib/labels'
import { cn } from '@/lib/utils'
import { useRun } from '@/store/hooks'
import { useMissionStore } from '@/store/mission'

/**
 * Altitude and heading against time, drawn as plain SVG. Each chart shows what the agent sees
 * (telemetry), the simulator's ground truth when there is one, the verifier's target band for
 * each task, and marks for injected faults and failed checks. A line that stops short of its band
 * is the failure made visible.
 */

/** Drawn at the panel's own width (320 px), so a 13 px label is 13 px on the screen. */
const W = 320
const H = 116
const MARGIN = { top: 16, right: 8, bottom: 22, left: 36 }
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
  /** The band's vertical extent: two parts when a heading's band crosses 180°. */
  parts: [low: number, high: number][]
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
        parts: [[expected.target - expected.tolerance, expected.target + expected.tolerance]],
        deviated: task.status === 'deviated',
      })
    }
    if (kind === 'yaw' && expected.metric === 'yaw_delta_deg') {
      const target = (expected.baseline ?? 0) + expected.target
      bands.push({
        key: id,
        from: task.startedAt,
        to: task.finishedAt ?? lastT,
        target,
        tolerance: expected.tolerance,
        parts: headingBand(target, expected.tolerance),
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
    const targets = bands.flatMap((band) => band.parts.flat())
    const domain =
      kind === 'altitude'
        ? paddedDomain(values, { minSpan: 60, padding: 6, include: [0, limitCm ?? 0, ...targets], clampLow: 0 })
        : paddedDomain(values, { minSpan: 60, padding: 8, include: [0, ...targets] })
    const y = scaleLinear(domain, [H - MARGIN.bottom, MARGIN.top])

    const toPath = (points: readonly (TelemetryPoint | TruthPoint)[]) => {
      const drawn = decimate(points, MAX_POINTS)
      const lines = kind === 'yaw' ? splitAtWrap(drawn, read) : [drawn]
      return lines.map((line) => linePath(line.map((p) => [x(p.t), y(read(p))] as const))).join(' ')
    }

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
      yTicks: kind === 'yaw' ? niceTicks(domain, 4, [15, 30, 45, 90, 180]) : niceTicks(domain, 4),
    }
  }, [kind, read, startedAt, telemetry, truth, tasks, order, limitCm])

  const { x, y, bands, lastT, telemetryPath, truthPath, xTicks, yTicks, end } = geometry
  const last = telemetry.at(-1)
  const unit = kind === 'altitude' ? ' cm' : '°'
  const title = kind === 'altitude' ? 'Altitude' : 'Heading'
  const baseline = H - MARGIN.bottom
  // The same 90 % as the altitude reading's warning (StatePanel).
  const nearLimit = limitCm !== undefined && telemetry.some((point) => point.altitudeCm >= limitCm * 0.9)

  return (
    <div>
      <p className="pb-1 text-xs text-muted-foreground">
        {title} ({unit.trim()})
      </p>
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
              {`${tick}`.replace('-', '−')}
            </text>
          </g>
        ))}
        {xTicks.map((tick) => (
          <text
            key={tick}
            x={x(startedAt + tick)}
            y={H - 6}
            // The last label ends at the chart's edge rather than running past it.
            textAnchor={x(startedAt + tick) > W - 20 ? 'end' : 'middle'}
            dx={x(startedAt + tick) > W - 20 ? W - x(startedAt + tick) : 0}
            className="fill-muted-foreground text-xs tabular-nums"
          >
            {`${tick / 1000} s`}
          </text>
        ))}

        {/* verifier target bands */}
        {bands.map((band) => {
          const left = x(Math.max(band.from, startedAt))
          const right = x(Math.min(Math.max(band.to, band.from + 300), end))
          return band.parts.map(([low, high]) => (
            <rect
              key={`${band.key}-${low}`}
              x={left}
              y={y(high)}
              width={Math.max(2, right - left)}
              height={Math.max(2, y(low) - y(high))}
              className={band.deviated ? 'fill-warn/20' : 'fill-foreground/10'}
            >
              <title>{`Step ${taskNumber(band.key)}: target ${Math.round(band.target)} ± ${band.tolerance}`}</title>
            </rect>
          ))
        })}

        {/* altitude limit: grey until the flight comes near it, like the reading above */}
        {kind === 'altitude' && limitCm !== undefined && (
          <g>
            <line
              x1={MARGIN.left}
              x2={W - MARGIN.right}
              y1={y(limitCm)}
              y2={y(limitCm)}
              className={nearLimit ? 'stroke-danger' : 'stroke-muted-foreground/60'}
              strokeWidth={0.75}
              strokeDasharray="2 4"
            />
            <text x={W - MARGIN.right} y={y(limitCm) - 3} textAnchor="end" className={cn('text-xs', nearLimit ? 'fill-danger' : 'fill-muted-foreground')}>
              Limit
            </text>
          </g>
        )}

        {/* where a fault was injected */}
        {markers
          .filter((m) => m.kind === 'fault' && m.t >= startedAt)
          .map((m, index) => (
            <line
              key={`${m.kind}-${m.t}-${index}`}
              x1={x(m.t)}
              x2={x(m.t)}
              y1={MARGIN.top}
              y2={baseline}
              className="stroke-warn/70"
              strokeWidth={1.25}
            >
              <title>{`Fault: ${m.label}`}</title>
            </line>
          ))}

        {/* ground truth (simulator only) and telemetry */}
        {truthPath && (
          <path d={truthPath} fill="none" className="stroke-text-secondary" strokeWidth={1.25} strokeDasharray="3 3" />
        )}
        {telemetryPath && (
          <path d={telemetryPath} fill="none" className="stroke-foreground" strokeWidth={1.5} strokeLinejoin="round" />
        )}

        {/* checks that failed, on the time axis of the chart of what they checked; a pass needs no mark */}
        {markers
          .filter((m) => m.kind === 'verify' && !m.ok && m.t >= startedAt && bands.some((band) => band.key === m.taskId))
          .map((m, index) => (
            <circle
              key={`v-${m.t}-${index}`}
              cx={x(m.t)}
              cy={baseline}
              r={2.5}
              className="fill-warn"
            >
              <title>{`Step ${taskNumber(m.taskId)}: ${m.label}`}</title>
            </circle>
          ))}

        {last && lastT >= startedAt && (
          <circle cx={x(last.t)} cy={y(read(last))} r={2.5} className="fill-foreground stroke-background" strokeWidth={1.5} />
        )}
      </svg>
    </div>
  )
}

function Legend({ hasTruth, hasFault }: { hasTruth: boolean; hasFault: boolean }) {
  return (
    <ul className="flex flex-wrap gap-x-3 gap-y-1 text-xs text-muted-foreground">
      <li className="flex items-center gap-1.5">
        <span className="h-0.5 w-3 rounded-full bg-foreground" aria-hidden /> Telemetry
      </li>
      {hasTruth && (
        <li className="flex items-center gap-1.5">
          <span className="w-3 border-t border-dashed border-text-secondary" aria-hidden /> Ground truth
        </li>
      )}
      <li className="flex items-center gap-1.5">
        <span className="h-2.5 w-3 rounded-[2px] bg-foreground/15" aria-hidden /> Target
      </li>
      {hasFault && (
        <li className="flex items-center gap-1.5">
          <span className="h-3 w-0.5 rounded-full bg-warn/70" aria-hidden /> Fault
        </li>
      )}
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
        <p className="text-xs text-muted-foreground">No telemetry yet</p>
      ) : (
        <>
          <Chart kind="altitude" {...shared} />
          <Chart kind="yaw" {...shared} />
          <Legend hasTruth={truth.length > 0} hasFault={markers.some((m) => m.kind === 'fault' && m.t >= startedAt)} />
        </>
      )}
    </section>
  )
}
