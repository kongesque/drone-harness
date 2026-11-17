import { describe, expect, it, vi } from 'vitest'
import * as THREE from 'three'
import type { TelemetryPoint, TruthPoint } from '@/events'
import { simulationAt, simulationTrack, simulationTrail, snapSimulation } from './simulator'
import { createStandIn, disposeScene } from './simulationScene'

const telemetry: TelemetryPoint = { t: 100, altitudeCm: 100, yawDeg: 0, forwardCm: 500, rightCm: 0, batteryPct: 90, flightState: 'moving' }
const truth: TruthPoint = { t: 101, altitudeCm: 120, yawDeg: 0, xCm: 100, yCm: 200, headingDeg: 90, flying: true }

describe('simulator pose source', () => {
  it('uses actual world position and heading instead of the driver estimate', () => {
    const track = simulationTrack([telemetry], [truth])
    expect(track.source).toBe('truth')
    expect(track.samples[0]).toMatchObject({ t: 101, flying: true, pose: { x: 2, y: 1.2, z: -1, pitch: 0, yaw: -Math.PI / 2 } })
    expect(track.samples[0].pose.roll).toBeCloseTo(0)
  })

  it('keeps the actual world heading after a takeoff resets telemetry yaw', () => {
    const track = simulationTrack([{ ...telemetry, yawDeg: 0 }], [{ ...truth, yawDeg: 0, headingDeg: 270 }])
    expect(track.samples[0].pose.yaw).toBeCloseTo(-Math.PI * 1.5)
  })

  it('supports recordings without full truth and never mixes coordinate frames', () => {
    const oldTruth = { t: 101, altitudeCm: 200, yawDeg: 90 }
    const track = simulationTrack([telemetry], [oldTruth])
    expect(track.source).toBe('estimate')
    expect(track.samples[0].pose).toMatchObject({ x: 0, y: 1, z: -5 })
    expect(track.samples[0].pose.yaw).toBeCloseTo(0)
  })

  it('keeps NaN and infinity out of the renderer and ignores missing world samples', () => {
    expect(simulationTrack([{ ...telemetry, forwardCm: Infinity }], []).samples).toEqual([])
    const track = simulationTrack([], [{ ...truth, xCm: NaN }, truth])
    expect(track.samples).toHaveLength(1)
    expect(simulationTrack([], []).samples).toEqual([])
  })

  it('trusts actual flight state when a takeoff has not yet been acknowledged', () => {
    expect(simulationTrack([{ ...telemetry, flightState: 'landed' }], [truth]).samples[0].flying).toBe(true)
  })

  it('shows the simulator banking during acceleration and braking', () => {
    const track = simulationTrack([], [{ ...truth, pitchDeg: -5, rollDeg: 3 }])
    expect(track.samples[0].pose.pitch).toBeCloseTo(-5 * Math.PI / 180)
    expect(track.samples[0].pose.roll).toBeCloseTo(-3 * Math.PI / 180)
  })
})

describe('simulation display clock', () => {
  it('plays 5 Hz positions at a steady recorded speed instead of speeding toward every update', () => {
    const samples = simulationTrack([], Array.from({ length: 11 }, (_, i) => ({
      ...truth, t: i * 200, xCm: i * 10, yCm: 0, headingDeg: 0,
    }))).samples
    for (let t = 0; t <= 2000; t += 1000 / 60) {
      expect(simulationAt(samples, t)!.pose.z).toBeCloseTo(-0.5 * t / 1000)
    }
    expect(simulationAt(samples, 5000)).toBe(samples.at(-1))
    expect(simulationAt(samples, -1)).toBe(samples[0])
  })

  it('takes the short rotation across wrapped headings', () => {
    const samples = simulationTrack([], [
      { ...truth, t: 0, headingDeg: 179 }, { ...truth, t: 200, headingDeg: -179 },
    ]).samples
    expect(Math.abs(simulationAt(samples, 100)!.pose.yaw)).toBeCloseTo(Math.PI)
  })

  it('does not animate a complete reverse flip when a full rotation returns to level', () => {
    const samples = simulationTrack([], [
      { ...truth, t: 0, pitchDeg: -350 }, { ...truth, t: 200, pitchDeg: 0 },
    ]).samples
    expect(simulationAt(samples, 100)!.pose.pitch).toBeCloseTo(-355 * Math.PI / 180)
  })

  it('holds at missing samples instead of inventing movement through a gap', () => {
    const samples = simulationTrack([], [truth, { ...truth, t: 3000, xCm: 500 }]).samples
    expect(simulationAt(samples, 1500)).toBe(samples[0])
    expect(simulationAt([], 100)).toBeUndefined()
  })
})

describe('flight trail and seeking', () => {
  it('retains both ends of a long flight within a fixed vertex budget', () => {
    const samples = Array.from({ length: 5000 }, (_, i) => ({ t: i, flying: true, pose: { x: i / 10, y: 1, z: 0, pitch: 0, yaw: 0, roll: 0 } }))
    const path = simulationTrail(samples, 100)
    expect(path).toHaveLength(100)
    expect(path[0]).toEqual([0, 1, 0])
    expect(path.at(-1)).toEqual([499.9, 1, 0])
  })

  it('keeps the landing point, so the trail reaches the ground', () => {
    const samples = simulationTrack([], [truth, { ...truth, t: 200, altitudeCm: 0, flying: false }]).samples
    expect(simulationTrail(samples).at(-1)).toEqual([2, 0, -1])
  })

  it('snaps on rewind, long seeks, and missing samples, while normal samples ease', () => {
    expect(snapSimulation(1000, 200)).toBe(true)
    expect(snapSimulation(1000, 5000)).toBe(true)
    expect(snapSimulation(undefined, 1000)).toBe(true)
    expect(snapSimulation(1000, undefined)).toBe(true)
    expect(snapSimulation(1000, 1200)).toBe(false)
  })
})

describe('scene resource cleanup', () => {
  it('releases shared model resources once on repeated mount/unmount', () => {
    const root = new THREE.Group()
    const geometry = new THREE.BoxGeometry()
    const texture = new THREE.Texture()
    const material = new THREE.MeshStandardMaterial({ map: texture })
    root.add(new THREE.Mesh(geometry, material), new THREE.Mesh(geometry, material))
    const disposeGeometry = vi.spyOn(geometry, 'dispose')
    const disposeMaterial = vi.spyOn(material, 'dispose')
    const disposeTexture = vi.spyOn(texture, 'dispose')
    disposeScene(root)
    expect(disposeGeometry).toHaveBeenCalledTimes(1)
    expect(disposeMaterial).toHaveBeenCalledTimes(1)
    expect(disposeTexture).toHaveBeenCalledTimes(1)
  })

  it('provides a visible local aircraft without loading any model', () => {
    const fallback = createStandIn()
    const size = new THREE.Box3().setFromObject(fallback).getSize(new THREE.Vector3())
    expect(size.x).toBeGreaterThan(0.3)
    expect(size.z).toBeGreaterThan(0.3)
    disposeScene(fallback)
  })
})
