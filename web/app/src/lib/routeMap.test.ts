import { describe, expect, it } from 'vitest'
import type { ActionSpec } from '@/events/types'
import { farthestCm, plannedRoute, routeLengthCm } from './routeMap.ts'

const near = (value: number, expected: number) => expect(Math.abs(value - expected)).toBeLessThan(0.01)

describe('plannedRoute', () => {
  it('stays at the takeoff point for a straight up-and-down flight', () => {
    const route = plannedRoute([{ kind: 'takeoff', heightCm: 100 }, { kind: 'hover', seconds: 3 }, { kind: 'land' }])
    expect(route).toEqual([{ forwardCm: 0, rightCm: 0 }])
    expect(routeLengthCm(route)).toBe(0)
  })

  it('moves forward, then right of the new heading after a turn', () => {
    const route = plannedRoute([
      { kind: 'move', direction: 'forward', cm: 100 },
      { kind: 'rotate', direction: 'cw', degrees: 90 },
      { kind: 'move', direction: 'forward', cm: 50 },
    ])
    near(route[1].forwardCm, 100)
    near(route[1].rightCm, 0)
    // Facing right after the turn, so forward now goes right on the map.
    near(route[2].forwardCm, 100)
    near(route[2].rightCm, 50)
  })

  it('puts left and back on the other side of the drone', () => {
    const route = plannedRoute([
      { kind: 'move', direction: 'left', cm: 40 },
      { kind: 'move', direction: 'back', cm: 30 },
    ])
    near(route[1].rightCm, -40)
    near(route[2].forwardCm, -30)
  })

  it('reads go relative to the heading', () => {
    const route = plannedRoute([
      { kind: 'rotate', direction: 'ccw', degrees: 90 },
      { kind: 'go', forwardCm: 100, rightCm: 0, upCm: 0 },
    ])
    near(route[1].forwardCm, 0)
    near(route[1].rightCm, -100)
  })

  it('flies home in a line, and faces the takeoff heading', () => {
    const actions: ActionSpec[] = [
      { kind: 'move', direction: 'forward', cm: 200 },
      { kind: 'rotate', direction: 'cw', degrees: 180 },
      { kind: 'return_home' },
      { kind: 'face_takeoff' },
      { kind: 'move', direction: 'forward', cm: 100 },
    ]
    const route = plannedRoute(actions)
    expect(route.map((point) => [Math.round(point.forwardCm), Math.round(point.rightCm)])).toEqual([
      [0, 0],
      [200, 0],
      [0, 0],
      [100, 0],
    ])
    near(routeLengthCm(route), 500)
    near(farthestCm(route), 200)
  })

  it('does not add a point for a move that goes nowhere', () => {
    expect(plannedRoute([{ kind: 'return_home' }])).toHaveLength(1)
  })
})
