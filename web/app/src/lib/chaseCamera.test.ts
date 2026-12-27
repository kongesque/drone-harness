import { describe, expect, it } from 'vitest'
import { angleBetween, between, CHASE, hiddenSides, outside, reach, turned } from './chaseCamera'

const room = { west: -3.1, east: 3.1, south: -3.4, north: 3.6, tall: 2.7 }
const inside = { x: 0, y: 1, z: 0 }

describe('the view behind the drone', () => {
  it('stays behind the drone as it turns', () => {
    expect(turned(CHASE, 0)).toEqual(CHASE)
    // Facing right (clockwise 90°, so -90° about Y) the viewer stands to the left.
    const right = turned({ x: 0, y: 0.6, z: 1.5 }, -Math.PI / 2)
    expect(right.x).toBeCloseTo(-1.5)
    expect(right.z).toBeCloseTo(0)
  })

  it('turns the short way round', () => {
    const deg = Math.PI / 180
    expect(angleBetween(170 * deg, -170 * deg)).toBeCloseTo(20 * deg)
    expect(angleBetween(-720 * deg, 10 * deg)).toBeCloseTo(10 * deg)
  })

  it('comes nearer for a wall and stays in the room', () => {
    expect(reach(room, inside, CHASE)).toBe(1)
    const at = { x: 0, y: 1, z: 2.5 } // 0.9 m from the south wall, the viewer beyond it
    const part = reach(room, at, CHASE)
    expect(part).toBeLessThan(1)
    expect(at.z + CHASE.z * part).toBeLessThan(-room.south)
    expect(hiddenSides(room, { x: at.x, y: at.y + CHASE.y * part, z: at.z + CHASE.z * part }).size).toBe(0)
  })

  it('looks through the wall when the drone is right at it', () => {
    const at = { x: 0, y: 1, z: 3.3 }
    const part = reach(room, at, CHASE)
    expect(Math.hypot(CHASE.x, CHASE.y, CHASE.z) * part).toBeCloseTo(0.75)
    expect([...hiddenSides(room, { x: 0, y: 1.3, z: at.z + CHASE.z * part })]).toEqual(['s'])
    expect([...hiddenSides(room, { x: -4, y: 3, z: 0 })]).toEqual(['w', 'top'])
  })

  it('knows when the drone has left the room', () => {
    expect(outside(room, inside)).toBe(0)
    expect(outside(room, { x: 0, y: 1, z: -4 })).toBeCloseTo(0.4)
    expect(outside(room, { x: 5, y: 1, z: 0 })).toBeCloseTo(1.9)
    expect(outside(room, { x: 0, y: 3, z: 0 })).toBeCloseTo(0.3)
  })

  it('finds what stands between two points', () => {
    const low = { x: -0.5, y: 0, z: 1 }
    const high = { x: 0.5, y: 1.5, z: 1.5 }
    expect(between({ x: 0, y: 1, z: 2 }, inside, low, high)).toBe(true)
    expect(between({ x: 0, y: 2.5, z: 2 }, { x: 0, y: 2, z: 0 }, low, high)).toBe(false)
    expect(between({ x: 2, y: 1, z: 2 }, { x: 2, y: 1, z: 0 }, low, high)).toBe(false)
    expect(between({ x: 0, y: 1, z: 0.8 }, inside, low, high)).toBe(false)
  })
})
