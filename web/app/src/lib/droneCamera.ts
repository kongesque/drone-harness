import type { ScenePose } from './simPose'
import type { Point } from './chaseCamera'

/**
 * The simulated drone's camera, as the server draws it (server/src/drone_harness/simroom/scene.py): the page shows
 * where it looks. `simroom/views.json` holds poses and pixels that the tests of both sides must agree with.
 */
export const DRONE_CAMERA = { width: 960, height: 720, focal: 920, tiltDeg: 10 }

/** The direction, in the scene's axes, of the picture's place `across`, `down` (0 to 1) for a drone at `pose`. */
export function lookingAt(pose: Pick<ScenePose, 'yaw'>, across: number, down: number): Point {
  const { width, height, focal, tiltDeg } = DRONE_CAMERA
  const tilt = (tiltDeg * Math.PI) / 180
  const x = ((across - 0.5) * width) / focal
  const below = ((down - 0.5) * height) / focal
  // In the drone's own axes first: right, up and back.
  const y = -Math.sin(tilt) - below * Math.cos(tilt)
  const z = -Math.cos(tilt) + below * Math.sin(tilt)
  const cos = Math.cos(pose.yaw)
  const sin = Math.sin(pose.yaw)
  return { x: x * cos + z * sin, y, z: z * cos - x * sin }
}

/** The place in the picture, 0 to 1, where a point of the scene shows. Null behind the camera. */
export function inPicture(pose: Pick<ScenePose, 'x' | 'y' | 'z' | 'yaw'>, point: Point): { across: number; down: number } | null {
  const { width, height, focal, tiltDeg } = DRONE_CAMERA
  const tilt = (tiltDeg * Math.PI) / 180
  const dx = point.x - pose.x
  const dz = point.z - pose.z
  const below = pose.y - point.y
  const right = dx * Math.cos(pose.yaw) - dz * Math.sin(pose.yaw)
  const ahead = -dx * Math.sin(pose.yaw) - dz * Math.cos(pose.yaw)
  const depth = ahead * Math.cos(tilt) + below * Math.sin(tilt)
  if (depth <= 0) return null
  const down = below * Math.cos(tilt) - ahead * Math.sin(tilt)
  return { across: 0.5 + (focal * right) / depth / width, down: 0.5 + (focal * down) / depth / height }
}
