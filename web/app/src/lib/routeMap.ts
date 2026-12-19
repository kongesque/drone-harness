import type { ActionSpec } from '@/events/types'

/** A place on the map, in cm from the takeoff point. Forward is the heading the drone took off with. */
export interface MapPoint {
  forwardCm: number
  rightCm: number
}

const radians = (degrees: number) => (degrees * Math.PI) / 180

/**
 * Where a plan would take the drone, seen from above: the takeoff point, then each place a move
 * ends at. Turns change the heading and nothing else. Height is not shown. `go` and the moves are
 * relative to where the drone is and which way it faces; `return_home` flies back to the takeoff
 * point and `face_takeoff` turns to the takeoff heading, as the flight server does.
 */
export function plannedRoute(actions: readonly ActionSpec[]): MapPoint[] {
  let forward = 0
  let right = 0
  let heading = 0 // degrees clockwise from the takeoff heading
  const points: MapPoint[] = [{ forwardCm: 0, rightCm: 0 }]

  const moveTo = (nextForward: number, nextRight: number) => {
    if (Math.hypot(nextForward - forward, nextRight - right) < 0.5) return
    forward = nextForward
    right = nextRight
    points.push({ forwardCm: forward, rightCm: right })
  }
  // One unit ahead of the drone, and one unit to its right, in forward and right.
  const ahead = () => [Math.cos(radians(heading)), Math.sin(radians(heading))] as const
  const beside = () => [-Math.sin(radians(heading)), Math.cos(radians(heading))] as const

  for (const action of actions) {
    switch (action.kind) {
      case 'rotate':
        heading += action.direction === 'cw' ? action.degrees : -action.degrees
        break
      case 'move': {
        const [aF, aR] = ahead()
        const [bF, bR] = beside()
        const sign = action.direction === 'forward' || action.direction === 'right' ? 1 : -1
        const [dF, dR] = action.direction === 'forward' || action.direction === 'back' ? [aF, aR] : [bF, bR]
        moveTo(forward + sign * dF * action.cm, right + sign * dR * action.cm)
        break
      }
      case 'go': {
        const [aF, aR] = ahead()
        const [bF, bR] = beside()
        moveTo(forward + aF * action.forwardCm + bF * action.rightCm, right + aR * action.forwardCm + bR * action.rightCm)
        break
      }
      case 'return_home':
        moveTo(0, 0)
        break
      case 'face_takeoff':
        heading = 0
        break
      default:
        break // takeoff, land, climbs, hovering, flips and speech stay where they are
    }
  }
  return points
}

/** How far the route goes in all, along its legs, in cm. */
export function routeLengthCm(points: readonly MapPoint[]): number {
  let total = 0
  for (let i = 1; i < points.length; i++) {
    total += Math.hypot(points[i].forwardCm - points[i - 1].forwardCm, points[i].rightCm - points[i - 1].rightCm)
  }
  return total
}

/** The farthest any of the points is from the takeoff point, in cm. */
export function farthestCm(points: readonly MapPoint[]): number {
  return points.reduce((far, point) => Math.max(far, Math.hypot(point.forwardCm, point.rightCm)), 0)
}
