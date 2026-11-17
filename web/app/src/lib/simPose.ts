import type { TelemetryPoint } from '@/events'

/**
 * Telemetry to the simulation view's scene, in metres and radians. The scene is Y-up, with the
 * takeoff heading along -Z and right along +X, the same frame as the flight server's console
 * (server/src/drone_harness/api/static/viewer.js). Kept free of Three.js so it can be tested.
 */
export interface ScenePose {
  x: number
  y: number
  z: number
  /** Euler angles for the 'YXZ' order: pitch about X, heading about Y, roll about Z. */
  pitch: number
  yaw: number
  roll: number
}

/** The drone resting on its takeoff pad, facing the takeoff heading. */
export const PAD_POSE: ScenePose = { x: 0, y: 0, z: 0, pitch: 0, yaw: 0, roll: 0 }

const RAD = Math.PI / 180

export function scenePose(point: TelemetryPoint | undefined): ScenePose {
  if (!point) return PAD_POSE
  return {
    x: (point.rightCm ?? 0) / 100,
    y: Math.max(0, point.altitudeCm) / 100,
    z: -(point.forwardCm ?? 0) / 100,
    // Yaw is clockwise seen from above; a positive rotation about +Y is counter-clockwise.
    pitch: (point.pitchDeg ?? 0) * RAD,
    yaw: -point.yawDeg * RAD,
    roll: -(point.rollDeg ?? 0) * RAD,
  }
}

/** Where the drone has been while airborne, as scene points, skipping samples that barely moved. */
export function trailPoints(points: readonly TelemetryPoint[], minStepM = 0.03): [number, number, number][] {
  const trail: [number, number, number][] = []
  for (const point of points) {
    if (point.flightState === 'landed') continue
    const { x, y, z } = scenePose(point)
    const last = trail.at(-1)
    if (last && Math.hypot(x - last[0], y - last[1], z - last[2]) < minStepM) continue
    trail.push([x, y, z])
  }
  return trail
}
