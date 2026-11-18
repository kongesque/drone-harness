import type { Phase } from '@/events'

/**
 * What the message box invites, by where the latest run is. Before any run it is generic; while
 * the agent is waiting on a question it is for the answer; while
 * the run is going it is for steering (and the drone commands are one slash away); once the run is
 * done it asks for the next instruction.
 */
export function composerPlaceholder(phase: Phase | undefined): string {
  if (phase === undefined) return 'Message the run, or type / for drone commands'
  if (phase === 'awaiting_reply') return 'Or reply directly…'
  if (phase === 'finished') return 'Give a follow-up instruction, or type / for drone commands'
  return 'Steer the run, or type / for drone commands'
}
