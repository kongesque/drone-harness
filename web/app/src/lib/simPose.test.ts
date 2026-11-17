import { describe, expect, it } from 'vitest'
import type { TelemetryPoint } from '@/events'
import { PAD_POSE, scenePose, trailPoints } from './simPose.ts'

const point = (extra: Partial<TelemetryPoint>): TelemetryPoint => ({
  t: 0,
  altitudeCm: 100,
  yawDeg: 0,
  batteryPct: 90,
  flightState: 'hovering',
  ...extra,
})

describe('scenePose', () => {
  it('rests on the pad with no telemetry', () => {
    expect(scenePose(undefined)).toBe(PAD_POSE)
  })

  it('puts forward along -Z, right along +X, and altitude up, in metres', () => {
    expect(scenePose(point({ forwardCm: 150, rightCm: -50, altitudeCm: 120 }))).toMatchObject({ x: -0.5, y: 1.2, z: -1.5 })
  })

  it('turns clockwise yaw into a negative rotation about +Y', () => {
    expect(scenePose(point({ yawDeg: 90 })).yaw).toBeCloseTo(-Math.PI / 2)
  })

  it('treats a missing position as the takeoff point and clamps altitude at the ground', () => {
    expect(scenePose(point({ altitudeCm: -3 }))).toMatchObject({ x: 0, y: 0, z: -0 })
  })
})

describe('trailPoints', () => {
  it('keeps airborne samples that moved, and drops landed ones', () => {
    const trail = trailPoints([
      point({ flightState: 'landed', altitudeCm: 0 }),
      point({ forwardCm: 0 }),
      point({ forwardCm: 1 }),
      point({ forwardCm: 100 }),
    ])
    expect(trail).toEqual([
      [0, 1, -0],
      [0, 1, -1],
    ])
  })
})
