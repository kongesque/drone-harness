import { sendCommand } from '@/commands/channel'
import type { Mode } from '@/events/types'
import { create } from 'zustand'
import { useChatsStore } from './chats'
import { rememberFlightMode, useLayoutStore } from './layout'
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
  /** The user's choice, remembered by the browser. */
  choose: (mode: Mode) => Promise<void>
  /** Asks the server to fly the chosen side: after choosing, and to try again. */
  apply: () => Promise<void>
}

export const useDroneSwitchStore = create<DroneSwitchStore>()((set, get) => ({
  connecting: false,
  problem: null,
  choose: (mode) => {
    useLayoutStore.getState().setFlightMode(mode)
    rememberFlightMode(mode)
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
 * Keeps the switch and the server's session together. On opening the page, and after the server
 * was away, the switch keeps its side (the one chosen last, or Drone) and the server is asked
 * to follow (hooks/useKeepConnecting); only a server already on the real drone decides, since a
 * page must not take it off the drone. After that a new session is a switch, by this tab or
 * another, and the switch shows what the server flies, so that two tabs do not fight over it.
 */
export function startFollowingServerSession(): () => void {
  let opening = true
  const stopStatus = useLiveStore.subscribe(({ status }) => {
    if (status !== 'open') opening = true
  })
  const stopMission = useMissionStore.subscribe((state, previous) => {
    const live = useLiveStore.getState()
    if (!live.active) return
    const session = state.mission.session
    if (!session || session === previous.mission.session) {
      // More of the same session: the stream resumed, the server had not restarted.
      if (session && live.status === 'open') opening = false
      return
    }
    if (previous.mission.session) {
      // The same stream started over, so what belonged to the old session goes with it: the count
      // of runs hidden by New mission, and which saved mission was the open one.
      useLiveStore.setState({ since: 0 })
      void useChatsStore.getState().refresh()
    }
    const keep = opening && session.mode === 'sim'
    opening = false
    if (!keep && !useDroneSwitchStore.getState().connecting) useLayoutStore.getState().setFlightMode(session.mode)
  })
  return () => {
    stopStatus()
    stopMission()
  }
}
