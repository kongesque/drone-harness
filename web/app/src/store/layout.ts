import type { ThinkingEffort } from '@/events/types'
import { create } from 'zustand'
import { parseRoute } from '@/lib/routes'
import { isCompact } from '@/lib/viewport'
import type { MissionState, Mode } from '@/events'
import { useMissionStore } from './mission'
import { keepOffered } from '@/lib/models'
import { useModelsStore } from './models'

/**
 * Which side panels are open, the settings dialog, and what was chosen in the message box. This is a
 * per-viewer convenience, so only the left rail's state, a live panel turned off, the camera
 * setting, the Drone | Simulator choice, and the model and its thinking level are remembered, and reading or writing storage may fail (private windows, blocked
 * site data) without breaking anything.
 */

const STORAGE_KEY = 'uav-ui.layout.v1'

interface Remembered {
  leftOpen: boolean
  /** The live panel was closed by hand beside the conversation: it stays closed until it is opened by hand. */
  panelOff: boolean
  showLiveCamera: boolean
  /** The side last chosen by hand. */
  flightMode: Mode
  model: string | null
  thinking: ThinkingEffort | null
}

function loadRemembered(): Remembered {
  const remembered: Remembered = {
    leftOpen: true, panelOff: false, showLiveCamera: false, flightMode: 'real', model: null, thinking: null,
  }
  try {
    const raw = localStorage.getItem(STORAGE_KEY)
    const saved: unknown = raw ? JSON.parse(raw) : null
    if (typeof saved === 'object' && saved !== null) {
      if ('leftOpen' in saved) remembered.leftOpen = saved.leftOpen !== false
      if ('panelOff' in saved) remembered.panelOff = saved.panelOff === true
      if ('showLiveCamera' in saved) remembered.showLiveCamera = saved.showLiveCamera === true
      if ('flightMode' in saved && saved.flightMode === 'sim') remembered.flightMode = 'sim'
      if ('model' in saved && typeof saved.model === 'string') remembered.model = saved.model
      // One the model does not have is passed over wherever it is used (lib/models).
      if ('thinking' in saved && typeof saved.thinking === 'string') remembered.thinking = saved.thinking as ThinkingEffort
    }
  } catch {
    // Storage unavailable or corrupt: use the defaults.
  }
  return remembered
}

/** Saves one change over what is stored, so a tab never writes back its old copy of the rest. */
function saveRemembered(change: Partial<Remembered>): void {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify({ ...loadRemembered(), ...change }))
  } catch {
    // The preference just will not be remembered.
  }
}

/** The pages of the settings dialog. */
export type SettingsPage = 'general' | 'models' | 'drone' | 'safety'

export interface LayoutStore {
  /** Left rail: shown (true) or hidden completely (false). */
  leftOpen: boolean
  /** Right panel: the live session panel. */
  rightOpen: boolean
  /** The live panel does not open by itself: it was closed by hand. */
  panelOff: boolean
  /** Setting: show the real drone's camera in the live panel. The drone sends video while any tab does. */
  showLiveCamera: boolean
  /**
   * Where the next run flies: the side chosen last with the switch, or the real drone when none
   * was. It can also follow the flight server for a while (store/droneSwitch).
   */
  flightMode: Mode
  /** The model the next request plans with; null follows the default in Settings. */
  model: string | null
  /** The thinking level chosen for the next request; null follows the server. */
  thinking: ThinkingEffort | null
  /** The live panel is wide, for a large view of the simulator's room. Not remembered. */
  roomWide: boolean
  settingsOpen: boolean
  /** The page the settings dialog shows. Not remembered. */
  settingsPage: SettingsPage
  searchOpen: boolean
  /** The sidebar as a drawer on a narrow screen. Not remembered. */
  railDrawerOpen: boolean
  setShowLiveCamera: (on: boolean) => void
  setFlightMode: (mode: Mode) => void
  /** Null goes back to the default. */
  setModel: (model: string | null) => void
  setThinking: (thinking: ThinkingEffort) => void
  setRoomWide: (wide: boolean) => void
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

/** The side chosen last, for a browser that stores nothing. */
let chosenMode = remembered.flightMode

/** Keeps the side of the Drone | Simulator switch that was chosen by hand for the next visit. */
export function rememberFlightMode(flightMode: Mode): void {
  chosenMode = flightMode
  saveRemembered({ flightMode })
}

/** The side chosen last, in this tab or another. Drone when none was. */
export function rememberedFlightMode(): Mode {
  try {
    if (localStorage.getItem(STORAGE_KEY)) return loadRemembered().flightMode
  } catch {
    // Storage unavailable.
  }
  return chosenMode
}

/**
 * Refreshing a saved mission (`/c/<id>`) opens its run, which opens the live panel. Starting with
 * the panel's space held means the loading circle and then the conversation sit where they will
 * stay, instead of the column jumping sideways when it opens.
 */
function opensOnAChat(): boolean {
  try {
    return !remembered.panelOff && !isCompact() && parseRoute(window.location.pathname).kind === 'chat'
  } catch {
    return false
  }
}

export const useLayoutStore = create<LayoutStore>()((set, get) => ({
  leftOpen: remembered.leftOpen,
  rightOpen: opensOnAChat(),
  panelOff: remembered.panelOff,
  showLiveCamera: remembered.showLiveCamera,
  flightMode: remembered.flightMode,
  model: remembered.model,
  thinking: remembered.thinking,
  roomWide: false,
  settingsOpen: false,
  settingsPage: 'general',
  searchOpen: false,
  railDrawerOpen: false,
  setShowLiveCamera: (showLiveCamera) => {
    set({ showLiveCamera })
    saveRemembered({ showLiveCamera })
  },
  setFlightMode: (flightMode) => set({ flightMode }),
  setModel: (model) => {
    set({ model })
    saveRemembered({ model })
  },
  setThinking: (thinking) => {
    set({ thinking })
    saveRemembered({ thinking })
  },
  setRoomWide: (roomWide) => set({ roomWide }),
  setSettingsOpen: (settingsOpen) => set({ settingsOpen }),
  setSettingsPage: (settingsPage) => set({ settingsPage }),
  openSettings: (settingsPage) => set({ settingsPage, settingsOpen: true }),
  setSearchOpen: (searchOpen) => set({ searchOpen }),
  setRailDrawerOpen: (railDrawerOpen) => set({ railDrawerOpen }),
  toggleLeft: () => {
    const leftOpen = !get().leftOpen
    set({ leftOpen })
    saveRemembered({ leftOpen })
  },
  toggleRight: () => {
    const rightOpen = !get().rightOpen
    set({ rightOpen })
    // Over the conversation it is a drawer: closing that says nothing about the next time.
    if (isCompact()) return
    set({ panelOff: !rightOpen })
    saveRemembered({ panelOff: !rightOpen })
  },
  setRightOpen: (rightOpen) => set({ rightOpen }),
}))

/**
 * Follows a change of the camera setting made in another tab: one that still showed the camera would
 * keep the drone's video running.
 */
export function startCameraSettingSync(): () => void {
  const follow = (event: StorageEvent) => {
    // A null key: the site's data was cleared.
    if (event.key === STORAGE_KEY || event.key === null) {
      useLayoutStore.setState({ showLiveCamera: loadRemembered().showLiveCamera })
    }
  }
  window.addEventListener('storage', follow)
  return () => window.removeEventListener('storage', follow)
}

/**
 * Whether the live panel opens by itself. Not on a screen where it floats over the conversation:
 * there it would cover the steps and the message box, which is where the drone is stopped from.
 * Nor once it was closed by hand, so the page stays where it was put.
 */
export function panelOpensItself(): boolean {
  return !isCompact() && !useLayoutStore.getState().panelOff
}

/** What a request to the flight server says about its model: only what was chosen in the message box. */
export function modelChoice(): { model?: { id: string }; thinking?: ThinkingEffort } {
  const layout = useLayoutStore.getState()
  // A model turned off since, or a level the model does not have, is left out: the server's own then applies.
  const { model, thinking } = keepOffered(useModelsStore.getState().setup, layout.model, layout.thinking)
  return { ...(model !== null && { model: { id: model } }), ...(thinking !== null && { thinking }) }
}

/**
 * Opens the live session panel once a run is initialized (see panelOpensItself): the plan
 * is written and, if it needed approval, approved, so the drone is about to move. While the agent
 * is still planning the panel stays shut and the thread shows the thinking dots. Returns an
 * unsubscribe function.
 */
export function startAutoOpenLiveSession(): () => void {
  const initialized = (mission: MissionState) =>
    Object.values(mission.runs).filter((run) => run.phase !== 'planning' && run.phase !== 'awaiting_reply' && run.phase !== 'awaiting_approval').length

  let previous = initialized(useMissionStore.getState().mission)
  // The app can open on a mission whose run is already under way.
  if (previous > 0 && panelOpensItself()) {
    useLayoutStore.getState().setRightOpen(true)
  }

  return useMissionStore.subscribe((state) => {
    const count = initialized(state.mission)
    if (count > previous && panelOpensItself()) {
      useLayoutStore.getState().setRightOpen(true)
    }
    previous = count
  })
}
