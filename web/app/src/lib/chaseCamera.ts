/**
 * Where the simulator's 3D view looks from while the drone is in its room: behind and a little above the drone, turning
 * with it. Kept free of Three.js so it can be tested. Metres, Y up, the takeoff heading along -Z, as in `simPose`.
 */
export interface Point {
  x: number
  y: number
  z: number
}

/** The room's walls and ceiling, as its file gives them: metres to the right of, and ahead of, the takeoff point. */
export interface RoomBounds {
  west: number
  east: number
  south: number
  north: number
  tall: number
}

export type Side = 'n' | 'e' | 's' | 'w' | 'top'

/** From the drone to the viewer, for a drone that faces the takeoff heading. */
export const CHASE: Point = { x: 0.28, y: 0.62, z: 1.5 }
/** The viewer keeps this far from a wall, and comes no nearer to the drone than `NEAREST_M` for it. */
const CLEARANCE_M = 0.12
const NEAREST_M = 0.75

/** `offset` turned with a drone that has turned by `yaw` (radians about Y, counter-clockwise from above). */
export function turned(offset: Point, yaw: number): Point {
  const cos = Math.cos(yaw)
  const sin = Math.sin(yaw)
  return { x: offset.x * cos + offset.z * sin, y: offset.y, z: offset.z * cos - offset.x * sin }
}

/** The short way from one angle to another, in radians. */
export function angleBetween(from: number, to: number): number {
  const turn = (to - from) % (2 * Math.PI)
  return turn > Math.PI ? turn - 2 * Math.PI : turn < -Math.PI ? turn + 2 * Math.PI : turn
}

/** How far outside the room a point is; 0 inside. */
export function outside(room: RoomBounds, at: Point): number {
  return Math.max(0, room.west - at.x, at.x - room.east, -at.z - room.north, room.south + at.z, at.y - room.tall)
}

/**
 * How much of the way from `at` to `at + offset` stays in the room, 0 to 1. With the drone right at a wall the viewer
 * stands behind that wall instead of in the drone: `hiddenSides` then says which walls to leave out.
 */
export function reach(room: RoomBounds, at: Point, offset: Point): number {
  const length = Math.hypot(offset.x, offset.y, offset.z)
  const along = (from: number, step: number, low: number, high: number) =>
    step > 0 ? (high - CLEARANCE_M - from) / step : step < 0 ? (low + CLEARANCE_M - from) / step : Infinity
  const free = Math.min(
    1,
    along(at.x, offset.x, room.west, room.east),
    along(at.z, offset.z, -room.north, -room.south),
    along(at.y, offset.y, -Infinity, room.tall),
  )
  return Math.min(1, Math.max(free, NEAREST_M / length))
}

/** The walls, or the ceiling, that a viewer stands behind. */
export function hiddenSides(room: RoomBounds, viewer: Point): Set<Side> {
  const sides = new Set<Side>()
  const edge = 0.06
  if (-viewer.z > room.north - edge) sides.add('n')
  if (-viewer.z < room.south + edge) sides.add('s')
  if (viewer.x > room.east - edge) sides.add('e')
  if (viewer.x < room.west + edge) sides.add('w')
  if (viewer.y > room.tall - edge) sides.add('top')
  return sides
}

/** Whether the line between two points passes through a box: what stands between the viewer and the drone. */
export function between(from: Point, to: Point, low: Point, high: Point): boolean {
  let near = 0
  let far = 1
  for (const axis of ['x', 'y', 'z'] as const) {
    const step = to[axis] - from[axis]
    if (Math.abs(step) < 1e-9) {
      if (from[axis] < low[axis] || from[axis] > high[axis]) return false
      continue
    }
    const a = (low[axis] - from[axis]) / step
    const b = (high[axis] - from[axis]) / step
    near = Math.max(near, Math.min(a, b))
    far = Math.min(far, Math.max(a, b))
  }
  return near <= far
}
