import { create } from 'zustand'
import { sendCommand } from '@/commands/channel'
import { useMissionStore } from './mission'

/** If a stop request gets no answer in this long, the UI says so. */
export const NO_RESPONSE_MS = 2000

export type StopAction = 'hold' | 'land' | 'kill'

/**
 * The UI's side of a stop request: which one is waiting for the backend's answer, and whether
 * the answer is overdue. What is actually true (holding, landing, motors cut) is
 * `mission.safety`, which only backend events change. A request that goes unanswered must be
 * visible, because then the hardware stop button is the only thing that works.
 */
export interface SafetyStore {
  pending: StopAction | null
  noResponse: boolean
  request: (action: StopAction) => void
  release: () => void
  clear: () => void
}

let timer: ReturnType<typeof setTimeout> | undefined

export const useSafetyStore = create<SafetyStore>()((set, get) => ({
  pending: null,
  noResponse: false,
  request: (action) => {
    clearTimeout(timer)
    set({ pending: action, noResponse: false })
    sendCommand({ type: 'safety.stop', action })
    timer = setTimeout(() => {
      if (get().pending === action) set({ noResponse: true })
    }, NO_RESPONSE_MS)
  },
  release: () => {
    clearTimeout(timer)
    set({ pending: null, noResponse: false })
    sendCommand({ type: 'safety.release' })
  },
  clear: () => {
    clearTimeout(timer)
    set({ pending: null, noResponse: false })
  },
}))

/** Clears a pending request as soon as the backend reports any safety state change. */
export function startSafetyWatcher(): () => void {
  return useMissionStore.subscribe((state, previous) => {
    if (state.mission.safety !== previous.mission.safety) useSafetyStore.getState().clear()
  })
}
