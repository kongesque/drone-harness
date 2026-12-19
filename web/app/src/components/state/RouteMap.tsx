import { useMemo } from 'react'
import { currentLimits, type TaskState } from '@/events'
import { farthestCm, plannedRoute, type MapPoint } from '@/lib/routeMap'
import { useRun } from '@/store/hooks'
import { useMissionStore } from '@/store/mission'

const W = 360
const H = 236
const CX = W / 2
const CY = H / 2
const RADIUS = 106 // px of the largest circle, so the map fills the panel

const DEFAULT_LIMIT_CM = 500

function metres(cm: number): string {
  const m = cm / 100
  return `${Number.isInteger(m) ? m : m.toFixed(1)} m`
}

/** A line through the points, as one SVG path. `pathLength` is 1 so the draw animation can use a unit dash. */
function line(points: readonly { x: number; y: number }[]): string {
  return points.map((p, i) => `${i === 0 ? 'M' : 'L'}${p.x.toFixed(1)} ${p.y.toFixed(1)}`).join(' ')
}

/**
 * The plan seen from above, forward up: the takeoff point, the safety radius, the route the plan
 * would fly and, once it flies, the trail the drone has really made. It is drawn from the plan and
 * the telemetry only, so a route appears when there is one, and an empty map says there is no plan.
 */
export function RouteMap({ runId }: { runId: string }) {
  const tasks = useRun(runId, (run) => run.tasks)
  const order = useRun(runId, (run) => run.taskOrder)
  const plan = useRun(runId, (run) => run.plan)
  const telemetry = useRun(runId, (run) => run.telemetry)
  const limitCm = useMissionStore((state) => currentLimits(state.mission)?.maxRadiusCm) ?? DEFAULT_LIMIT_CM

  const route = useMemo<MapPoint[]>(() => {
    if (!tasks || !order) return []
    const live = order.map((id) => tasks[id]).filter((task): task is TaskState => !!task && task.status !== 'replaced')
    return plannedRoute(live.map((task) => task.action))
  }, [tasks, order])

  const flown = useMemo(() => (telemetry ?? []).filter((p) => p.forwardCm !== undefined && p.rightCm !== undefined), [telemetry])

  const farthest = Math.max(farthestCm(route), ...flown.map((p) => Math.hypot(p.forwardCm ?? 0, p.rightCm ?? 0)))
  // Scale to the limit circle; a route that goes past it shrinks the map so it still fits.
  const scale = RADIUS / Math.max(limitCm, farthest * 1.05)
  const at = (point: MapPoint) => ({ x: CX + point.rightCm * scale, y: CY - point.forwardCm * scale })

  const routeXY = route.map(at)
  const pastLimit = farthestCm(route) > limitCm
  const hasRoute = route.length > 1
  const trail = flown.map((p) => at({ forwardCm: p.forwardCm ?? 0, rightCm: p.rightCm ?? 0 }))
  const latest = flown.at(-1)
  const here = trail.at(-1)
  // Heading is turned from where the drone faced at its first sample, which is the takeoff heading.
  const heading = latest && flown[0] ? latest.yawDeg - flown[0].yawDeg : 0

  const caption = !plan ? 'No plan yet' : hasRoute ? 'Route' : 'Stays above takeoff'
  let length = 0
  for (let i = 1; i < route.length; i++) {
    length += Math.hypot(route[i].forwardCm - route[i - 1].forwardCm, route[i].rightCm - route[i - 1].rightCm)
  }

  return (
    <section aria-label="Planned route">
      <div className="flex items-baseline justify-between pb-1 text-xs text-muted-foreground">
        <p>{caption}</p>
        {hasRoute && <p className="tabular-nums">{metres(length)}</p>}
      </div>
      <svg viewBox={`0 0 ${W} ${H}`} className="block w-full" role="img" aria-label="Top-down map of the planned route, forward is up">
        <circle cx={CX} cy={CY} r={RADIUS} fill="none" className="stroke-border-strong" strokeDasharray="2 4" />
        <text x={CX} y={CY - RADIUS - 4} textAnchor="middle" className="fill-muted-foreground text-[10px]">
          {metres(limitCm)}
        </text>
        <circle cx={CX} cy={CY} r={4} fill="none" className="stroke-muted-foreground" strokeWidth={1.25} />

        {hasRoute && (
          <g key={`${plan?.id}:${plan?.version}`}>
            <path
              d={line(routeXY)}
              pathLength={1}
              fill="none"
              strokeWidth={1.5}
              strokeLinejoin="round"
              strokeLinecap="round"
              className={`motion-safe:animate-route-draw ${pastLimit ? 'stroke-warn' : 'stroke-muted-foreground'}`}
            />
            {routeXY.slice(1).map((p, i) => (
              <circle key={i} cx={p.x} cy={p.y} r={2.5} className={pastLimit ? 'fill-warn' : 'fill-muted-foreground'} />
            ))}
          </g>
        )}

        {trail.length > 1 && (
          <path d={line(trail)} fill="none" strokeWidth={2} strokeLinejoin="round" className="stroke-foreground" />
        )}
        {here && (
          <g transform={`translate(${here.x.toFixed(1)} ${here.y.toFixed(1)}) rotate(${heading.toFixed(1)})`}>
            <path d="M0 -7 L5 5 L0 2 L-5 5 Z" className="fill-foreground stroke-background" strokeWidth={1.5} strokeLinejoin="round" />
          </g>
        )}
      </svg>
    </section>
  )
}
