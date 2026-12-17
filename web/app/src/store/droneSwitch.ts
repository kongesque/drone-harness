import { sendCommand } from '@/commands/channel'
import type { Mode } from '@/events/types'
import { create } from 'zustand'
import { useChatsStore } from './chats'
import { useLayoutStore } from './layout'
import { useLiveStore } from './live'
import { useMissionStore } from './mission'

/**
 * The Drone | Simulator switch. The flight server flies one of the two and can change while it
 * runs. Choosing the other side asks it to, and it says why when it cannot (the drone is not
 * there, or something is flying). The choice is `flightMode`; what the server really flies is the
 * mission's `session.mode`.
 */
export interface DroneSwitchStore {
  /** A switch is waiting for the server's answer. Reaching the drone can take a few seconds. */
  connecting: boolean
  /** Why the server did not switch, the last time it was asked. */
  problem: string | null
  choose: (mode: Mode) => Promise<void>
  /** Asks the server to fly the chosen side: after choosing, and to try again. */
  apply: () => Promise<void>
}

export const useDroneSwitchStore = create<DroneSwitchStore>()((set, get) => ({
  connecting: false,
  problem: null,
  choose: (mode) => {
    useLayoutStore.getState().setFlightMode(mode)
    set({ problem: null })
    return get().apply()
  },
  apply: async () => {
    // The request in flight looks at the choice again when it returns.
    if (get().connecting) return
    set({ connecting: true })
    let asked: Mode
    let problem: string | null
    do {
      asked = useLayoutStore.getState().flightMode
      const result = await sendCommand({ type: 'drone.switch', mode: asked })
      problem = result && !result.accepted ? (result.reason ?? 'The request was not sent.') : null
    } while (useLayoutStore.getState().flightMode !== asked)
    set({ connecting: false, problem })
  },
}))

/**
 * Follows the server when it starts a session: on opening the page, after it restarts, and after
 * a switch (this tab's or another's). The switch then shows what the server flies.
 */
export function startFollowingServerSession(): () => void {
  return useMissionStore.subscribe((state, previous) => {
    const session = state.mission.session
    if (!session || session === previous.mission.session || !useLiveStore.getState().active) return
    if (previous.mission.session) {
      // The same stream started over, so what belonged to the old session goes with it: the count
      // of runs hidden by New mission, and which saved mission was the open one.
      useLiveStore.setState({ since: 0 })
      void useChatsStore.getState().refresh()
    }
    if (!useDroneSwitchStore.getState().connecting) useLayoutStore.getState().setFlightMode(session.mode)
  })
}
