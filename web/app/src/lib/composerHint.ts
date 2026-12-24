import type { Phase, SafetyState } from '@/events'

/**
 * What the message box invites, by what it can do now. A stop that was asked for comes first: after
 * a hover nothing flies until /resume. While the agent waits on a question it is for the answer.
 * While a run goes it takes no instructions, only stops, so it names them; once the run is done it
 * asks for the next instruction. A touch screen has no Esc, and usually little room.
 */
export function composerPlaceholder(
  phase: Phase | undefined,
  safety: SafetyState = 'normal',
  touch = false,
  failedLanding = false,
): string {
  if (failedLanding) return touch ? 'Type /land' : 'Type /land to try again'
  if (safety === 'killed') return touch ? 'Restart the server' : 'Restart the flight server to fly again'
  if (safety === 'holding') return touch ? 'Type /resume' : 'Type /resume to fly again'
  if (phase === 'awaiting_reply') return 'Or reply directly…'
  if (phase === undefined || phase === 'finished') {
    return touch ? 'Give a follow-up' : 'Give a follow-up, or type / for drone commands'
  }
  return touch ? 'Type / to stop' : 'Press Esc to stop, or type / for drone commands'
}
