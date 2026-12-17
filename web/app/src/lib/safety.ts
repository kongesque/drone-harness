import type { SafetyState, StopSource } from '@/events'

/**
 * Rules for the safety controls. They live here, away from React, so they can be tested.
 * The UI only asks for a stop. The backend decides, and its `safety.state` event is what changes
 * what the UI shows.
 */

export interface SafetyAvailability {
  hold: boolean
  land: boolean
  kill: boolean
  /** Resume after a hold. */
  release: boolean
}

const NONE: SafetyAvailability = { hold: false, land: false, kill: false, release: false }

/**
 * Which controls make sense right now. Nothing is available without a session. With an earlier
 * mission on screen (`live` false) the state is that log's, not the drone's, so every control is
 * offered and the server decides.
 */
export function safetyAvailability(hasSession: boolean, state: SafetyState, live = true): SafetyAvailability {
  if (!hasSession) return NONE
  if (!live) return { hold: true, land: true, kill: true, release: true }
  switch (state) {
    case 'normal':
      return { hold: true, land: true, kill: true, release: false }
    case 'holding':
      return { hold: false, land: true, kill: true, release: true }
    case 'landing':
      // Once landing, only cutting the motors is still meaningful.
      return { hold: false, land: false, kill: true, release: false }
    case 'killed':
      return { ...NONE, kill: true }
  }
}

/**
 * Esc means Hold, from anywhere, including with the composer focused. A key press that something
 * else already handled (a menu or popover closing on Esc calls preventDefault) is not ours.
 */
export function shouldTriggerHold(event: {
  key: string
  repeat: boolean
  defaultPrevented: boolean
  isComposing: boolean
}): boolean {
  return event.key === 'Escape' && !event.repeat && !event.defaultPrevented && !event.isComposing
}

/** Cutting the motors mid-air is a crash, so Kill needs a deliberate one-second press. */
export const KILL_HOLD_MS = 1000

/**
 * Whether Esc has anything to stop. No only when the page is following the flight server and every
 * run is over: a hold would then send nothing to the drone and just block the next instruction.
 * Without that knowledge (a saved mission on screen, a lost link) the answer is yes.
 */
export function escapeCanStop(following: boolean, phases: readonly (string | undefined)[]): boolean {
  return !following || phases.some((phase) => phase !== 'finished')
}

/** The one hold nobody asked for: a landing that did not happen. /land tries it again. */
export function landingFailed(state: SafetyState, source: StopSource | null | undefined): boolean {
  return state === 'holding' && source === 'supervisor'
}

/** Who asked for a stop, said only when it was not you, here. */
export const STOP_SOURCE_LABEL: Record<StopSource, string | null> = {
  ui: null,
  hardware: 'stop button',
  agent: 'agent',
  supervisor: 'safety layer',
}

export const SAFETY_STATE_LABEL: Record<Exclude<SafetyState, 'normal'>, string> = {
  holding: 'Holding',
  landing: 'Landing',
  killed: 'Emergency stop sent',
}

/**
 * Tracks a press-and-hold. It completes once the press has lasted `durationMs`, and releasing
 * early cancels it. Time is passed in, so tests need no timers.
 */
export function createHoldTracker(durationMs: number) {
  let startedAt: number | null = null
  return {
    get active() {
      return startedAt !== null
    },
    start(now: number) {
      if (startedAt === null) startedAt = now
    },
    cancel() {
      startedAt = null
    },
    update(now: number): { progress: number; done: boolean } {
      if (startedAt === null) return { progress: 0, done: false }
      const progress = Math.min(1, Math.max(0, (now - startedAt) / durationMs))
      if (progress >= 1) {
        startedAt = null
        return { progress: 1, done: true }
      }
      return { progress, done: false }
    },
  }
}
