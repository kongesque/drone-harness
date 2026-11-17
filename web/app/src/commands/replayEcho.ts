import type { SafetyState } from '@/events'
import { PREFLIGHT_REQUIRED, preflightRows, summarizePreflight } from '@/lib/preflight'
import { findFixtureByInstruction } from '@/sources/fixtures'
import { useMissionStore } from '@/store/mission'
import { usePlayerStore } from '@/store/player'
import type { CommandChannel } from './channel.ts'

/** How long the stand-in waits before "the backend" answers. */
export const ACK_DELAY_MS = 250

/**
 * A stand-in for the backend while the UI is driven by a recorded replay, so the controls can be
 * tried end to end. It does what a backend would:
 * - a stop request pauses the recorded mission, and an acknowledging `safety.state` event comes
 *   back a moment later; resuming plays the recording again;
 * - a new instruction starts the recording that matches it, if there is one, but only once
 *   pre-flight has passed: the gate is enforced here, the way a backend would enforce it;
 * - confirming the flight area passes the last pre-flight check.
 * It goes away when the live socket exists.
 */
export function createReplayEcho(): CommandChannel {
  return {
    send(message) {
      switch (message.type) {
        case 'safety.stop': {
          usePlayerStore.getState().pause()
          const state: SafetyState =
            message.action === 'hold' ? 'holding' : message.action === 'land' ? 'landing' : 'killed'
          setTimeout(() => acknowledge(state), ACK_DELAY_MS)
          return
        }
        case 'safety.release':
          usePlayerStore.getState().play()
          setTimeout(() => acknowledge('normal'), ACK_DELAY_MS)
          return
        case 'preflight.confirm': {
          const summary = summarizePreflight(preflightRows(useMissionStore.getState().mission.preflight))
          if (!summary.canConfirm) return { accepted: false, reason: 'Wait for the automatic checks to pass.' }
          setTimeout(confirmArea, ACK_DELAY_MS)
          return { accepted: true }
        }
        case 'run.start': {
          const { mission } = useMissionStore.getState()
          if (PREFLIGHT_REQUIRED && !summarizePreflight(preflightRows(mission.preflight)).ready) {
            return { accepted: false, reason: 'Pre-flight checks are not complete.' }
          }
          const name = findFixtureByInstruction(message.instruction)
          if (!name) {
            return {
              accepted: false,
              reason: 'No live drone is connected. Pick a recorded run under Recent in the sidebar to replay it.',
            }
          }
          usePlayerStore.getState().load(name, { autoplay: true })
          return { accepted: true }
        }
        case 'user.message':
          return { accepted: false, reason: 'This is a recorded run, so it cannot take messages. Start a new mission to try your own.' }
        default:
          return
      }
    },
  }
}

function confirmArea(): void {
  const { mission, push } = useMissionStore.getState()
  push([
    {
      seq: mission.lastSeq + 0.5,
      t: mission.now,
      type: 'preflight.check',
      check: 'area_clear',
      state: 'pass',
      detail: 'Confirmed by the presenter',
    },
  ])
}

function acknowledge(state: SafetyState): void {
  const { mission, push } = useMissionStore.getState()
  // A half-step sequence number slots between recorded events: it is newer than everything
  // delivered so far, yet older than the next recorded event, so the recording keeps applying.
  push([{ seq: mission.lastSeq + 0.5, t: mission.now, type: 'safety.state', state, source: 'ui' }])
}
