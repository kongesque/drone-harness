import type { TelemetryPoint, TruthPoint } from '@/events'
import { decimate } from './chart'
import { scenePose, type ScenePose } from './simPose'

export interface SimulationSample {
  t: number
  pose: ScenePose
  flying: boolean
}

export interface SimulationTrack {
  source: 'truth' | 'estimate'
  samples: SimulationSample[]
}

const finite = (values: unknown[]) => values.every((value) => typeof value === 'number' && Number.isFinite(value))

/** Old recordings lack full ground truth. Never combine positions from different coordinate frames. */
export function simulationTrack(telemetry: readonly TelemetryPoint[], truth: readonly TruthPoint[]): SimulationTrack {
  const latest = truth.at(-1)
  if (latest && finite([latest.xCm, latest.yCm, latest.altitudeCm, latest.headingDeg, latest.t, latest.pitchDeg ?? 0, latest.rollDeg ?? 0])) {
    return {
      source: 'truth',
      samples: truth
        .filter((point) => finite([point.xCm, point.yCm, point.altitudeCm, point.headingDeg, point.t, point.pitchDeg ?? 0, point.rollDeg ?? 0]))
        .map((point) => ({
          t: point.t,
          pose: {
            x: point.yCm! / 100, y: Math.max(0, point.altitudeCm) / 100, z: -point.xCm! / 100,
            pitch: (point.pitchDeg ?? 0) * Math.PI / 180,
            yaw: -point.headingDeg! * Math.PI / 180, roll: -(point.rollDeg ?? 0) * Math.PI / 180,
          },
          flying: point.flying ?? point.altitudeCm > 5,
        })),
    }
  }
  return {
    source: 'estimate',
    samples: telemetry
      .filter((point) => finite([
        point.t, point.altitudeCm, point.yawDeg, point.forwardCm ?? 0, point.rightCm ?? 0,
        point.rollDeg ?? 0, point.pitchDeg ?? 0,
      ]))
      .map((point) => ({ t: point.t, pose: scenePose(point), flying: point.flightState !== 'landed' })),
  }
}

/** Keep the whole retained flight, including both ends, with bounded GPU storage. */
export function simulationTrail(samples: readonly SimulationSample[], max: number): SimulationSample[] {
  const points: SimulationSample[] = []
  for (let i = 0; i < samples.length; i++) {
    const sample = samples[i]
    const { x, y, z } = sample.pose
    const last = points.at(-1)?.pose
    if (!last || i === samples.length - 1 || Math.hypot(x - last.x, y - last.y, z - last.z) >= 0.03) {
      points.push(sample)
    }
  }
  return decimate(points, max)
}

/** Seeking, replacing a recording, or reconnecting must not animate a fictional flight between poses. */
export function snapSimulation(previousT: number | undefined, nextT: number | undefined): boolean {
  return previousT === undefined || nextT === undefined || nextT < previousT || nextT - previousT > 1000
}

/** Interpolate on the recorded clock, without extrapolating or overshooting between samples. */
export function simulationAt(samples: readonly SimulationSample[], t: number): SimulationSample | undefined {
  const first = samples[0]
  const last = samples.at(-1)
  if (!first || !last) return undefined
  if (t <= first.t) return first
  if (t >= last.t) return last
  let low = 0
  let high = samples.length - 1
  while (high - low > 1) {
    const middle = (low + high) >>> 1
    if (samples[middle].t <= t) low = middle
    else high = middle
  }
  const a = samples[low]
  const b = samples[high]
  if (b.t - a.t > 1000) return a // a telemetry gap is not evidence of a flight through the gap
  const f = (t - a.t) / (b.t - a.t)
  const lerp = (start: number, end: number) => start + (end - start) * f
  const angle = (start: number, end: number) => {
    const tau = 2 * Math.PI
    const delta = ((end - start + Math.PI) % tau + tau) % tau - Math.PI
    return start + delta * f
  }
  return {
    t,
    flying: a.flying,
    pose: {
      x: lerp(a.pose.x, b.pose.x), y: lerp(a.pose.y, b.pose.y), z: lerp(a.pose.z, b.pose.z),
      pitch: angle(a.pose.pitch, b.pose.pitch), yaw: angle(a.pose.yaw, b.pose.yaw), roll: angle(a.pose.roll, b.pose.roll),
    },
  }
}
