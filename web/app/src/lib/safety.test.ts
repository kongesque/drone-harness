import { describe, expect, it } from 'vitest'
import { createHoldTracker, escapeCanStop, safetyAvailability, shouldTriggerHold } from './safety.ts'

describe('safetyAvailability', () => {
  it('offers nothing without a session', () => {
    expect(safetyAvailability(false, 'normal')).toEqual({ hold: false, land: false, kill: false, release: false })
  })

  it('offers hold, land, and kill in normal flight, and no release', () => {
    expect(safetyAvailability(true, 'normal')).toEqual({ hold: true, land: true, kill: true, release: false })
  })

  it('offers everything while an earlier mission is on screen: only the server knows the state', () => {
    expect(safetyAvailability(true, 'holding', false)).toEqual({ hold: true, land: true, kill: true, release: true })
    expect(safetyAvailability(false, 'normal', false).hold).toBe(false)
  })

  it('offers release (and land and kill, but not another hold) while holding', () => {
    expect(safetyAvailability(true, 'holding')).toEqual({ hold: false, land: true, kill: true, release: true })
  })

  it('leaves only kill while landing', () => {
    expect(safetyAvailability(true, 'landing')).toEqual({ hold: false, land: false, kill: true, release: false })
  })

  it('leaves nothing once the motors are cut', () => {
    expect(safetyAvailability(true, 'killed')).toEqual({ hold: false, land: false, kill: true, release: false })
  })
})

describe('shouldTriggerHold', () => {
  const press = (overrides: Partial<Parameters<typeof shouldTriggerHold>[0]> = {}) => ({
    key: 'Escape',
    repeat: false,
    defaultPrevented: false,
    isComposing: false,
    ...overrides,
  })

  it('fires on a plain Escape press', () => {
    expect(shouldTriggerHold(press())).toBe(true)
  })

  it('ignores other keys', () => {
    expect(shouldTriggerHold(press({ key: 'Enter' }))).toBe(false)
  })

  it('ignores key repeat, so holding Esc does not spam requests', () => {
    expect(shouldTriggerHold(press({ repeat: true }))).toBe(false)
  })

  it('ignores an Escape that already closed a menu or popover', () => {
    expect(shouldTriggerHold(press({ defaultPrevented: true }))).toBe(false)
  })

  it('ignores Escape while an input method is composing text', () => {
    expect(shouldTriggerHold(press({ isComposing: true }))).toBe(false)
  })
})

describe('createHoldTracker', () => {
  it('reports progress and completes after the full duration', () => {
    const hold = createHoldTracker(1000)
    hold.start(100)
    expect(hold.update(350)).toEqual({ progress: 0.25, done: false })
    expect(hold.update(1100)).toEqual({ progress: 1, done: true })
    expect(hold.active).toBe(false)
  })

  it('cancels when released early, and starts over on the next press', () => {
    const hold = createHoldTracker(1000)
    hold.start(0)
    hold.update(600)
    hold.cancel()
    expect(hold.active).toBe(false)
    expect(hold.update(2000)).toEqual({ progress: 0, done: false })
    hold.start(2000)
    expect(hold.update(2500)).toEqual({ progress: 0.5, done: false })
  })

  it('ignores a second start while already holding', () => {
    const hold = createHoldTracker(1000)
    hold.start(0)
    hold.start(500)
    expect(hold.update(1000)).toEqual({ progress: 1, done: true })
  })

  it('does nothing when it was never started', () => {
    expect(createHoldTracker(1000).update(5000)).toEqual({ progress: 0, done: false })
  })
})

describe('escapeCanStop', () => {
  it('has nothing to stop on a new mission, or once every run is over', () => {
    expect(escapeCanStop(true, [])).toBe(false)
    expect(escapeCanStop(true, ['finished', 'finished'])).toBe(false)
  })

  it('stops a run that is still going', () => {
    expect(escapeCanStop(true, ['finished', 'planning'])).toBe(true)
    expect(escapeCanStop(true, ['executing'])).toBe(true)
  })

  it('stops anyway when the page cannot tell what the drone is doing', () => {
    expect(escapeCanStop(false, [])).toBe(true)
    expect(escapeCanStop(false, ['finished'])).toBe(true)
  })
})
