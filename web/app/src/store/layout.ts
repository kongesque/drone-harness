import { create } from 'zustand'
import { DEFAULT_MODEL_ID, MODELS } from '@/lib/models'
import { parseRoute } from '@/lib/routes'
import type { MissionState, Mode } from '@/events'
import { useMissionStore } from './mission'

/**
 * Which side panels are open, and the settings dialog. This is a per-viewer convenience, so only
 * the left rail's state and the one setting are remembered, and reading or writing storage may fail (private windows, blocked
 * site data) without breaking anything.
 */

const STORAGE_KEY = 'uav-ui.layout.v1'

interface Remembered {
  leftOpen: boolean
  autoOpenLivePanel: boolean
  modelId: string
}

function loadRemembered(): Remembered {
  const remembered: Remembered = { leftOpen: true, autoOpenLivePanel: true, modelId: DEFAULT_MODEL_ID }
  try {
    const raw = localStorage.getItem(STORAGE_KEY)
    const saved: unknown = raw ? JSON.parse(raw) : null
    if (typeof saved === 'object' && saved !== null) {
      if ('leftOpen' in saved) remembered.leftOpen = saved.leftOpen !== false
      if ('autoOpenLivePanel' in saved) remembered.autoOpenLivePanel = saved.autoOpenLivePanel !== false
      if ('modelId' in saved && MODELS.some((model) => model.id === saved.modelId)) remembered.modelId = String(saved.modelId)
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
  /** The model the next run uses. Shared by the box on the New mission page and the one in a run. */
  modelId: string
  /**
   * Where the next run flies: the simulator or the real drone. Deliberately not remembered, so
   * every visit starts in the simulator and the real drone is always a choice made this time.
   */
  flightMode: Mode
  settingsOpen: boolean
  searchOpen: boolean
  /** The sidebar as a drawer on a narrow screen. Not remembered. */
  railDrawerOpen: boolean
  setAutoOpenLivePanel: (on: boolean) => void
  setModelId: (id: string) => void
  setFlightMode: (mode: Mode) => void
  setSettingsOpen: (open: boolean) => void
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
    return remembered.autoOpenLivePanel && parseRoute(window.location.pathname).kind === 'chat'
  } catch {
    return false
  }
}

export const useLayoutStore = create<LayoutStore>()((set, get) => ({
  leftOpen: remembered.leftOpen,
  rightOpen: opensOnAChat(),
  autoOpenLivePanel: remembered.autoOpenLivePanel,
  modelId: remembered.modelId,
  flightMode: 'sim',
  settingsOpen: false,
  searchOpen: false,
  railDrawerOpen: false,
  setAutoOpenLivePanel: (autoOpenLivePanel) => {
    set({ autoOpenLivePanel })
    saveRemembered({ leftOpen: get().leftOpen, autoOpenLivePanel, modelId: get().modelId })
  },
  setModelId: (modelId) => {
    set({ modelId })
    saveRemembered({ leftOpen: get().leftOpen, autoOpenLivePanel: get().autoOpenLivePanel, modelId })
  },
  setFlightMode: (flightMode) => set({ flightMode }),
  setSettingsOpen: (settingsOpen) => set({ settingsOpen }),
  setSearchOpen: (searchOpen) => set({ searchOpen }),
  setRailDrawerOpen: (railDrawerOpen) => set({ railDrawerOpen }),
  toggleLeft: () => {
    const leftOpen = !get().leftOpen
    set({ leftOpen })
    saveRemembered({ leftOpen, autoOpenLivePanel: get().autoOpenLivePanel, modelId: get().modelId })
  },
  toggleRight: () => set((state) => ({ rightOpen: !state.rightOpen })),
  setRightOpen: (rightOpen) => set({ rightOpen }),
}))

/**
 * Opens the live session panel once a run is initialized (unless the setting is off): the plan
 * is written and, if it needed approval, approved, so the drone is about to move. While the agent
 * is still planning the panel stays shut and the thread shows the thinking dots. Closing the
 * panel by hand sticks until the next run is initialized. Returns an unsubscribe function.
 */
export function startAutoOpenLiveSession(): () => void {
  const initialized = (mission: MissionState) =>
    Object.values(mission.runs).filter((run) => run.phase !== 'planning' && run.phase !== 'awaiting_approval').length

  let previous = initialized(useMissionStore.getState().mission)
  // The app can open on a mission whose run is already under way.
  if (previous > 0 && useLayoutStore.getState().autoOpenLivePanel) useLayoutStore.getState().setRightOpen(true)

  return useMissionStore.subscribe((state) => {
    const count = initialized(state.mission)
    if (count > previous && useLayoutStore.getState().autoOpenLivePanel) useLayoutStore.getState().setRightOpen(true)
    previous = count
  })
}
