import { create } from 'zustand'
import { parseRoute } from '@/lib/routes'
import { isCompactViewport } from '@/lib/viewport'
import type { MissionState, Mode, ThinkingEffort } from '@/events'
import { useMissionStore } from './mission'

/**
 * Which side panels are open, and the settings dialog. This is a per-viewer convenience, so only
 * the left rail's state and the one setting are remembered, and reading or writing storage may fail (private windows, blocked
 * site data) without breaking anything.
 */

const STORAGE_KEY = 'uav-ui.layout.v1'

export type SettingsPage = 'general' | 'models' | 'safety'

export type ResponseMode = 'instant' | ThinkingEffort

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

export interface LayoutStore {
  /** Left rail: shown (true) or hidden completely (false). */
  leftOpen: boolean
  /** Right panel: the live session panel. */
  rightOpen: boolean
  /** Setting: open the live session panel by itself when a run starts. */
  autoOpenLivePanel: boolean
  /**
   * Where the next run flies: the simulator or the real drone. Deliberately not remembered, so
   * every visit starts in the simulator and the real drone is always a choice made this time.
   */
  flightMode: Mode
  /**
   * How much the model reasons on the next natural-language request. Each visit starts on Instant.
   */
  responseMode: ResponseMode
  /**
   * Per-run model override chosen from the composer, or null to follow the configured default.
   */
  selectedModel: string | null
  settingsOpen: boolean
  settingsPage: SettingsPage
  searchOpen: boolean
  /** The sidebar as a drawer on a narrow screen. Not remembered. */
  railDrawerOpen: boolean
  setAutoOpenLivePanel: (on: boolean) => void
  setFlightMode: (mode: Mode) => void
  setResponseMode: (mode: ResponseMode) => void
  setSelectedModel: (model: string | null) => void
  setSettingsOpen: (open: boolean) => void
  setSettingsPage: (page: SettingsPage) => void
  setSearchOpen: (open: boolean) => void
  setRailDrawerOpen: (open: boolean) => void
  toggleLeft: () => void
  toggleRight: () => void
  setRightOpen: (open: boolean) => void
}

const remembered = loadRemembered()

/**
 * Refreshing a saved mission (`/c/<id>`) reserves the live panel on wide screens when auto-open
 * is enabled. Starting with the panel's space held means the loading circle and then the
 * conversation sit where they will stay, instead of the column jumping sideways when it opens.
 */
function opensOnAChat(): boolean {
  try {
    return remembered.autoOpenLivePanel && !isCompactViewport() && parseRoute(window.location.pathname).kind === 'chat'
  } catch {
    return false
  }
}

export const useLayoutStore = create<LayoutStore>()((set, get) => ({
  leftOpen: remembered.leftOpen,
  rightOpen: opensOnAChat(),
  autoOpenLivePanel: remembered.autoOpenLivePanel,
  flightMode: 'sim',
  responseMode: 'instant',
  selectedModel: null,
  settingsOpen: false,
  settingsPage: 'general',
  searchOpen: false,
  railDrawerOpen: false,
  setAutoOpenLivePanel: (autoOpenLivePanel) => {
    set({ autoOpenLivePanel })
    saveRemembered({ leftOpen: get().leftOpen, autoOpenLivePanel })
  },
  setFlightMode: (flightMode) => set({ flightMode }),
  setResponseMode: (responseMode) => set({ responseMode }),
  setSelectedModel: (selectedModel) => set({ selectedModel }),
  setSettingsOpen: (settingsOpen) => set({ settingsOpen }),
  setSettingsPage: (settingsPage) => set({ settingsPage }),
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
 * Opens the docked live session panel once a run is initialized (unless the setting is off): the plan
 * is written and, if it needed approval, approved, so the drone is about to move. While the agent
 * is still planning the panel stays shut and the thread shows the thinking dots. Closing the
 * panel by hand sticks until the next run is initialized. Returns an unsubscribe function.
 */
export function startAutoOpenLiveSession(): () => void {
  const initialized = (mission: MissionState) =>
    Object.values(mission.runs).filter((run) => run.phase !== 'planning' && run.phase !== 'awaiting_reply' && run.phase !== 'awaiting_approval').length
  const openDockedPanel = () => {
    const layout = useLayoutStore.getState()
    if (layout.autoOpenLivePanel && !isCompactViewport()) layout.setRightOpen(true)
  }

  let previous = initialized(useMissionStore.getState().mission)
  // The app can open on a mission whose run is already under way.
  if (previous > 0) openDockedPanel()

  return useMissionStore.subscribe((state) => {
    const count = initialized(state.mission)
    if (count > previous) openDockedPanel()
    previous = count
  })
}
