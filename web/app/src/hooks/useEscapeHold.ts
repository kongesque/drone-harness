import { useEffect } from 'react'
import { escapeCanStop, safetyAvailability, shouldTriggerHold } from '@/lib/safety'
import { useLiveStore } from '@/store/live'
import { useMissionStore } from '@/store/mission'
import { useSafetyStore } from '@/store/safety'

/** Asks for a hold if there is something to hold. Returns whether it did. */
export function requestHoldIfPossible(): boolean {
  const { session, safety, runOrder, runs } = useMissionStore.getState().mission
  const { active, status } = useLiveStore.getState()
  if (!safetyAvailability(session !== null, safety.state, active).hold) return false
  const following = active && status !== 'reconnecting' && status !== 'closed'
  if (!escapeCanStop(following, runOrder.map((id) => runs[id]?.phase))) return false
  useSafetyStore.getState().request('hold')
  return true
}

/**
 * Esc is Hold, from anywhere on the page, including with the message box focused. It is the one
 * fast path left now that the safety buttons are slash commands, so it must stay reliable: no
 * menu in this app uses Esc, and an Esc that a popover already used to close itself is ignored.
 */
export function useEscapeHold(): void {
  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (shouldTriggerHold(event)) requestHoldIfPossible()
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [])
}
