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
  error: string | null
  request: (action: StopAction) => void
  release: () => void
  clear: () => void
}

let timer: ReturnType<typeof setTimeout> | undefined
let requestId = 0

export const useSafetyStore = create<SafetyStore>()((set, get) => ({
  pending: null,
  noResponse: false,
  error: null,
  request: (action) => {
    const id = ++requestId
    clearTimeout(timer)
    set({ pending: action, noResponse: false, error: null })
    timer = setTimeout(() => {
      if (id === requestId && get().pending === action) set({ noResponse: true })
    }, NO_RESPONSE_MS)
    void Promise.resolve(sendCommand({ type: 'safety.stop', action })).then((result) => {
      if (id !== requestId || !result || result.accepted) return
      clearTimeout(timer)
      set({ pending: null, noResponse: false, error: result.reason ?? 'Stop request declined.' })
    })
  },
  release: () => {
    get().clear()
    const id = requestId
    void Promise.resolve(sendCommand({ type: 'safety.release' })).then((result) => {
      if (id === requestId && result && !result.accepted) set({ error: result.reason ?? 'Request declined.' })
    })
  },
  clear: () => {
    requestId++
    clearTimeout(timer)
    set({ pending: null, noResponse: false, error: null })
  },
}))

/** Clears a pending request as soon as the backend reports any safety state change. */
export function startSafetyWatcher(): () => void {
  return useMissionStore.subscribe((state, previous) => {
    const request = useSafetyStore.getState()
    if (state.mission.session !== previous.mission.session) {
      request.clear()
      return
    }
    if (state.mission.safety === previous.mission.safety) return
    if (request.pending !== 'kill' || state.mission.safety.state === 'killed') request.clear()
  })
}
