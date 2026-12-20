import type { ThinkingEffort } from '@/events/types'
import { create } from 'zustand'
import { parseRoute } from '@/lib/routes'
import { isCompact } from '@/lib/viewport'
import type { MissionState, Mode } from '@/events'
import { useMissionStore } from './mission'
import { usePageStore } from './page'

/**
 * Which side panels are open, and the settings dialog. This is a per-viewer convenience, so only
 * the left rail's state and the one setting are remembered, and reading or writing storage may fail (private windows, blocked
 * site data) without breaking anything.
 */

const STORAGE_KEY = 'uav-ui.layout.v1'

interface Remembered {
  leftOpen: boolean
  autoOpenLivePanel: boolean
}

function loadRemembered(): Remembered {
  const remembered: Remembered = { leftOpen: true, autoOpenLivePanel: true }
  try {
    const raw = localStorage.getItem(STORAGE_KEY)
    const saved: unknown = raw ? JSON.parse(raw) : null
    if (typeof saved === 'object' && saved !== null) {
      if ('leftOpen' in saved) remembered.leftOpen = saved.leftOpen !== false
      if ('autoOpenLivePanel' in saved) remembered.autoOpenLivePanel = saved.autoOpenLivePanel !== false
    }
  } catch {
    // Storage unavailable or corrupt: use the defaults.
  }
  return remembered
}

function saveRemembered(remembered: Remembered): void {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(remembered))
  } catch {
    // The preference just will not be remembered.
  }
}

/** The pages of the settings dialog. */
export type SettingsPage = 'general' | 'drone' | 'safety'

export interface LayoutStore {
  /** Left rail: shown (true) or hidden completely (false). */
  leftOpen: boolean
  /** Right panel: the live session panel. */
  rightOpen: boolean
  /** Setting: open the live session panel by itself when a run starts. */
  autoOpenLivePanel: boolean
  /**
   * Where the next run flies: the simulator or the real drone, as chosen with the switch. Not
   * remembered by the browser: it follows what the flight server is flying (store/droneSwitch).
   */
  flightMode: Mode
  /** The model the next request plans with; null follows the server. Not remembered. */
  model: string | null
  /** The thinking level chosen for the next request; null follows the server. Not remembered. */
  thinking: ThinkingEffort | null
  settingsOpen: boolean
  /** The page the settings dialog shows. Not remembered. */
  settingsPage: SettingsPage
  searchOpen: boolean
  /** The sidebar as a drawer on a narrow screen. Not remembered. */
  railDrawerOpen: boolean
  setAutoOpenLivePanel: (on: boolean) => void
  setFlightMode: (mode: Mode) => void
  setModel: (model: string) => void
  setThinking: (thinking: ThinkingEffort) => void
  setSettingsOpen: (open: boolean) => void
  setSettingsPage: (page: SettingsPage) => void
  /** Open the settings dialog on one page. */
  openSettings: (page: SettingsPage) => void
  setSearchOpen: (open: boolean) => void
  setRailDrawerOpen: (open: boolean) => void
  toggleLeft: () => void
  toggleRight: () => void
  setRightOpen: (open: boolean) => void
}

const remembered = loadRemembered()

/**
 * Refreshing a saved mission (`/c/<id>`) opens its run, which opens the live panel (unless the
 * setting is off). Starting with the panel's space held means the loading circle and then the
 * conversation sit where they will stay, instead of the column jumping sideways when it opens.
 */
function opensOnAChat(): boolean {
  try {
    return remembered.autoOpenLivePanel && !isCompact() && parseRoute(window.location.pathname).kind === 'chat'
  } catch {
    return false
  }
}

export const useLayoutStore = create<LayoutStore>()((set, get) => ({
  leftOpen: remembered.leftOpen,
  rightOpen: opensOnAChat(),
  autoOpenLivePanel: remembered.autoOpenLivePanel,
  flightMode: 'sim',
  model: null,
  thinking: null,
  settingsOpen: false,
  settingsPage: 'general',
  searchOpen: false,
  railDrawerOpen: false,
  setAutoOpenLivePanel: (autoOpenLivePanel) => {
    set({ autoOpenLivePanel })
    saveRemembered({ leftOpen: get().leftOpen, autoOpenLivePanel })
  },
  setFlightMode: (flightMode) => set({ flightMode }),
  setModel: (model) => set({ model }),
  setThinking: (thinking) => set({ thinking }),
  setSettingsOpen: (settingsOpen) => set({ settingsOpen }),
  setSettingsPage: (settingsPage) => set({ settingsPage }),
  openSettings: (settingsPage) => set({ settingsPage, settingsOpen: true }),
  setSearchOpen: (searchOpen) => set({ searchOpen }),
  setRailDrawerOpen: (railDrawerOpen) => set({ railDrawerOpen }),
  toggleLeft: () => {
    const leftOpen = !get().leftOpen
    set({ leftOpen })
    saveRemembered({ leftOpen, autoOpenLivePanel: get().autoOpenLivePanel })
  },
  toggleRight: () => set((state) => ({ rightOpen: !state.rightOpen })),
  setRightOpen: (rightOpen) => set({ rightOpen }),
}))

/**
 * Whether the live panel opens by itself. Not on a screen where it floats over the conversation:
 * there it would cover the steps and the message box, which is where the drone is stopped from.
 */
export function panelOpensItself(): boolean {
  return useLayoutStore.getState().autoOpenLivePanel && !isCompact()
}

/** What a request to the flight server says about its model: only what was chosen in the message box. */
export function modelChoice(): { model?: { id: string }; thinking?: ThinkingEffort } {
  const { model, thinking } = useLayoutStore.getState()
  return { ...(model !== null && { model: { id: model } }), ...(thinking !== null && { thinking }) }
}

/**
 * Opens the live session panel once a run is initialized (see panelOpensItself): the plan
 * is written and, if it needed approval, approved, so the drone is about to move. While the agent
 * is still planning the panel stays shut and the thread shows the thinking dots. Closing the
 * panel by hand sticks until the next run is initialized. Returns an unsubscribe function.
 */
export function startAutoOpenLiveSession(): () => void {
  const initialized = (mission: MissionState) =>
    mission.session?.benchmark
      ? 0
      : Object.values(mission.runs).filter((run) => run.phase !== 'planning' && run.phase !== 'awaiting_reply' && run.phase !== 'awaiting_approval').length

  let previous = initialized(useMissionStore.getState().mission)
  // The app can open on a mission whose run is already under way.
  if (previous > 0 && usePageStore.getState().page.kind !== 'benchmark' && panelOpensItself()) {
    useLayoutStore.getState().setRightOpen(true)
  }

  return useMissionStore.subscribe((state) => {
    const count = initialized(state.mission)
    if (count > previous && usePageStore.getState().page.kind !== 'benchmark' && panelOpensItself()) {
      useLayoutStore.getState().setRightOpen(true)
    }
    previous = count
  })
}
