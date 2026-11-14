import { useEffect } from 'react'
import { safetyAvailability, shouldTriggerHold } from '@/lib/safety'
import { useMissionStore } from '@/store/mission'
import { useSafetyStore } from '@/store/safety'

/**
 * Esc is Hold, from anywhere on the page, including with the message box focused. It is the one
 * fast path left now that the safety buttons are slash commands, so it must stay reliable: no
 * menu in this app uses Esc, and an Esc that a popover already used to close itself is ignored.
 */
/** Asks for a hold if one can be asked for right now. Returns whether it did. */
export function requestHoldIfPossible(): boolean {
  const { session, safety } = useMissionStore.getState().mission
  if (!safetyAvailability(session !== null, safety.state).hold) return false
  useSafetyStore.getState().request('hold')
  return true
}

export function useEscapeHold(): void {
  const hasSession = useMissionStore((state) => state.mission.session !== null)
  const safetyState = useMissionStore((state) => state.mission.safety.state)
  const request = useSafetyStore((store) => store.request)
  const canHold = safetyAvailability(hasSession, safetyState).hold

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (canHold && shouldTriggerHold(event)) request('hold')
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [canHold, request])
}
