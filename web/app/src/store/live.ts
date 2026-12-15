import { useMemo } from 'react'
import type { NextModel } from '@/events'
import { visibleRunIds } from '@/lib/status'
import { isCompactViewport } from '@/lib/viewport'
import { fetchChat } from '@/sources/chats'
import { create } from 'zustand'
import { LiveConnection, fetchLastSeq, probeLiveServer, type LiveStatus } from '@/sources/live'
import { configuredModel, loadProvider } from '@/sources/provider'
import { startNewChat, useChatsStore } from './chats'
import { useLayoutStore } from './layout'
import { missionSink, useMissionStore } from './mission'
import { usePlayerStore } from './player'

/**
 * Which source drives the UI: the live flight server, or a saved mission shown as it finished.
 *
 * On start the app asks whether a flight server answers (through the Vite proxy). If one does,
 * the UI goes live: the mission store follows the server's event stream and requests go to the
 * server. Opening an earlier saved mission shows its saved log; "New mission" switches back.
 *
 * The server keeps one conversation per session, so live runs accumulate. "New mission" hides
 * the runs before it (`since`) instead of deleting them; the server still remembers them.
 */
export interface LiveStore {
  /** null while the first check is in flight. */
  available: boolean | null
  /** The UI follows the live stream (not a saved log). */
  active: boolean
  status: LiveStatus
  /** Current server model while the mission store is showing a saved run. */
  archivedNextModel?: NextModel
  /** Runs before this index belong to an earlier mission and are not shown. */
  since: number
  detect: () => Promise<boolean>
  /**
   * Follows the live stream. The backlog it starts with is the session so far; with `fresh`
   * its runs are hidden, for New mission. Without, they show, as after a page reload.
   */
  connect: (options?: { fresh?: boolean; onLoaded?: () => void }) => void
  disconnect: () => void
  /** Shows the New mission page and keeps the stream open. */
  startMission: () => void
}

let connection: LiveConnection | null = null

const OPEN_TIMEOUT_MS = 10_000

/** `since` while a fresh connection's backlog is still arriving: no run is shown yet. */
const HIDE_ALL = Number.MAX_SAFE_INTEGER

export const useLiveStore = create<LiveStore>()((set, get) => ({
  available: null,
  active: false,
  status: 'closed',
  since: 0,
  detect: async () => {
    const available = await probeLiveServer()
    set({ available })
    return available
  },
  connect: (options) => {
    if (get().active) return
    usePlayerStore.getState().unload()
    // A new stream starts with session.started, which rebuilds the mission from the server.
    missionSink.replace([])
    // The backlog can take several batches. For a fresh mission, hide every run until it has
    // arrived, then hide just the runs it held. `onLoaded` runs once, when it has all arrived.
    let backlogSeq: number | null | undefined
    let loaded = false
    const hideBacklog = () => {
      if (backlogSeq === undefined) return
      const { lastSeq, runOrder } = useMissionStore.getState().mission
      if (backlogSeq !== null && lastSeq < backlogSeq) return
      if (options?.fresh && get().since === HIDE_ALL) set({ since: runOrder.length })
      if (!loaded) {
        loaded = true
        options?.onLoaded?.()
      }
    }
    void fetchLastSeq().then((seq) => {
      backlogSeq = seq
      hideBacklog()
    })
    connection = new LiveConnection({
      sink: missionSink,
      onStatus: (status) => set({ status }),
      onBatch: (batch) => {
        const wasLoaded = loaded
        hideBacklog()
        // The server named a saved mission: show the name in the sidebar and top bar. The list
        // is fetched again rather than patched, since the server's copy wins over an old event.
        if (batch.some((event) => event.type === 'chat.titled')) void useChatsStore.getState().refresh()
        if (wasLoaded && batch.some((event) => event.type === 'model.configured')) {
          useLayoutStore.getState().setSelectedModel(null)
        }
      },
    })
    set({ active: true, since: options?.fresh ? HIDE_ALL : 0 })
    connection.start()
  },
  disconnect: () => {
    connection?.stop()
    connection = null
    set({ active: false, since: 0 })
  },
  startMission: () => {
    set({ since: useMissionStore.getState().mission.runOrder.length })
  },
}))

/**
 * The runs the conversation shows: all of a saved log, or the live runs of the current mission.
 * Selected as a joined string so a telemetry sample does not hand out a new array.
 */
export function useVisibleRunIds(): string[] {
  const since = useLiveStore((state) => (state.active ? state.since : 0))
  const key = useMissionStore((state) => visibleRunIds(state.mission, since).join('\n'))
  return useMemo(() => (key === '' ? [] : key.split('\n')), [key])
}

/** A mission is open: a saved log is loaded, or the live session has a run since New mission. */
export function useHasMission(): boolean {
  const replay = usePlayerStore((state) => state.fixture !== null)
  const live = useLiveStore((state) => state.active)
  const visible = useVisibleRunIds()
  return live ? visible.length > 0 : replay
}

export function useLiveDrone(): boolean {
  const active = useLiveStore((state) => state.active)
  const real = useMissionStore((state) => state.mission.session?.mode === 'real')
  return active && real
}

/** The saved mission on screen: the live one's chat, or the saved one being shown. */
export function useShownChatId(): string | undefined {
  const fixture = usePlayerStore((state) => state.fixture)
  const live = useLiveStore((state) => state.active)
  const visible = useVisibleRunIds()
  const liveChat = useMissionStore((state) => (visible[0] ? state.mission.runs[visible[0]]?.chatId : undefined))
  if (live) return liveChat
  return fixture?.startsWith('chat:') ? fixture.slice(5) : undefined
}

/**
 * "New mission": live when a server is there, otherwise the empty page. Live, the server
 * is told too, so the next run opens a new saved chat and the planner forgets the old mission.
 */
export function newMission(): void {
  const live = useLiveStore.getState()
  if (live.available) {
    if (live.active) live.startMission()
    else live.connect({ fresh: true })
    // Straight to the server: the app's request channel may not be registered yet here.
    void startNewChat()
  } else {
    usePlayerStore.getState().unload()
  }
}

/**
 * Opens a saved mission. The one the server is still adding to opens live, so you can keep
 * flying it; an earlier one opens as it was saved, finished. Resolves with a reason when
 * it could not be opened.
 */
export async function openChat(id: string): Promise<string | null> {
  const live = useLiveStore.getState()
  const chats = useChatsStore
  chats.setState({ opening: id, openError: null })
  // Reserve space for the docked panel so the conversation loads in place. On compact screens,
  // open the mission itself without an overlay in front of the conversation.
  const layout = useLayoutStore.getState()
  if (isCompactViewport()) layout.setRightOpen(false)
  else if (layout.autoOpenLivePanel) layout.setRightOpen(true)
  // Always clear the loading state, whatever goes wrong.
  const giveUp = setTimeout(() => chats.setState((s) => (s.opening === id ? { opening: null } : s)), OPEN_TIMEOUT_MS)
  const done = () => {
    clearTimeout(giveUp)
    chats.setState((s) => (s.opening === id ? { opening: null } : s))
  }
  if (live.available && chats.getState().current === id) {
    if (live.active) {
      useLiveStore.setState({ since: 0 })
      done()
    } else {
      live.connect({ onLoaded: done })
    }
    return null
  }
  try {
    const [chat, provider] = await Promise.all([
      fetchChat(id),
      loadProvider(AbortSignal.timeout?.(1500)).catch(() => undefined),
    ])
    // Another mission was chosen while this one loaded: leave the screen to it.
    if (chats.getState().opening !== id) return null
    useLiveStore.getState().disconnect()
    useLiveStore.setState({ archivedNextModel: configuredModel(provider) })
    usePlayerStore.getState().loadEvents(`chat:${id}`, chat.events)
    return null
  } catch (error) {
    return error instanceof Error ? error.message : 'The mission could not be opened.'
  } finally {
    done()
  }
}

if (import.meta.hot) {
  import.meta.hot.dispose(() => connection?.stop())
}
