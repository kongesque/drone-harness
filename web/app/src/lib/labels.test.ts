import { describe, expect, it } from 'vitest'
import {
  describeAction,
  formatElapsed,
  formatModel,
  formatMs,
  formatSigned,
  formatValue,
  taskNumber,
} from './labels.ts'

describe('formatMs', () => {
  it.each([
    [0, '0 ms'],
    [820, '820 ms'],
    [4200, '4.2 s'],
    [59_949, '59.9 s'],
    [65_000, '1 min 5 s'],
    [60_000, '1 min'],
    [119_600, '2 min'],
  ])('formats %d ms as %s', (input, expected) => {
    expect(formatMs(input)).toBe(expected)
  })
})

describe('formatValue and formatSigned', () => {
  it('uses cm for altitude and distance, and degrees for yaw', () => {
    expect(formatValue('altitude_cm', 81.6)).toBe('82 cm')
    expect(formatValue('yaw_delta_deg', 57.9)).toBe('58°')
    expect(formatValue('distance_cm', 98.4)).toBe('98 cm')
    expect(formatSigned('distance_cm', 2)).toBe('+2 cm')
  })

  it('shows an explicit sign, with a real minus', () => {
    expect(formatSigned('yaw_delta_deg', 32)).toBe('+32°')
    expect(formatSigned('yaw_delta_deg', -4.2)).toBe('−4°')
    expect(formatValue('yaw_delta_deg', -160)).toBe('−160°')
    expect(formatValue('yaw_delta_deg', -0.2)).toBe('0°')
    expect(formatSigned('altitude_cm', 0)).toBe('0 cm')
  })
})

describe('describeAction', () => {
  it('describes each action in plain language', () => {
    expect(describeAction({ kind: 'takeoff' })).toBe('Take off')
    expect(describeAction({ kind: 'rotate', direction: 'ccw', degrees: 45 })).toBe(
      'Rotate counter-clockwise 45°',
    )
    expect(describeAction({ kind: 'ascend', cm: 50 })).toBe('Climb 50 cm')
    expect(describeAction({ kind: 'move', direction: 'back', cm: 30 })).toBe('Move back 30 cm')
    expect(describeAction({ kind: 'abort' })).toBe('Abort the mission')
  })
})

describe('formatModel and taskNumber', () => {
  it('joins model and effort', () => {
    expect(formatModel({ id: 'claude-fable-5-2', effort: 'medium' })).toBe('claude-fable-5-2 · medium')
    expect(formatModel({ id: 'claude-fable-5-2' })).toBe('claude-fable-5-2')
    expect(formatModel(undefined)).toBeNull()
  })

  it('drops the t prefix from task ids', () => {
    expect(taskNumber('t3b')).toBe('3b')
    expect(taskNumber('t12')).toBe('12')
  })
})

describe('formatElapsed', () => {
  it('counts whole seconds, then minutes', () => {
    expect(formatElapsed(0)).toBe('0 s')
    expect(formatElapsed(54_900)).toBe('54 s')
    expect(formatElapsed(100_000)).toBe('1 min 40 s')
    expect(formatElapsed(120_000)).toBe('2 min')
    expect(formatElapsed(-5)).toBe('0 s')
  })
})
