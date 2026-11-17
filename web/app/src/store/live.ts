import { useMemo } from 'react'
import { create } from 'zustand'
import { LiveConnection, fetchLastSeq, probeLiveServer, type LiveStatus } from '@/sources/live'
import { missionSink, useMissionStore } from './mission'
import { usePlayerStore } from './player'

/**
 * Which source drives the UI: the live flight server, or recorded replays.
 *
 * On start the app asks whether a flight server answers (through the Vite proxy). If one does,
 * the UI goes live: the mission store follows the server's event stream and requests go to the
 * server. Opening a recorded run switches to replay; "New mission" switches back.
 *
 * The server keeps one conversation per session, so live runs accumulate. "New mission" hides
 * the runs before it (`since`) instead of deleting them; the server still remembers them.
 */
export interface LiveStore {
  /** null while the first check is in flight. */
  available: boolean | null
  /** The UI follows the live stream (not a replay). */
  active: boolean
  status: LiveStatus
  /** Runs before this index belong to an earlier mission and are not shown. */
  since: number
  detect: () => Promise<boolean>
  /**
   * Follows the live stream. The backlog it starts with is the session so far; with `fresh`
   * its runs are hidden, for New mission. Without, they show, as after a page reload.
   */
  connect: (options?: { fresh?: boolean }) => void
  disconnect: () => void
  /** Shows the New mission page and keeps the stream open. */
  startMission: () => void
}

let connection: LiveConnection | null = null

/** `since` while a fresh connection's backlog is still arriving: no run is shown yet. */
const HIDE_ALL = Number.MAX_SAFE_INTEGER

export const useLiveStore = create<LiveStore>()((set, get) => ({
  available: null,
  active: false,
  status: 'closed',
  since: 0,
  detect: async () => {
    const available = forcedReplay() ? false : await probeLiveServer()
    set({ available })
    return available
  },
  connect: (options) => {
    if (get().active) return
    usePlayerStore.getState().unload()
    // A new stream starts with session.started, which rebuilds the mission from the server.
    missionSink.replace([])
    // For a fresh mission, hide every run until the backlog has arrived (it can take several
    // batches), then hide just the runs it held.
    let backlogSeq: number | null | undefined
    const hideBacklog = () => {
      const { lastSeq, runOrder } = useMissionStore.getState().mission
      if (backlogSeq === undefined || get().since !== HIDE_ALL) return
      if (backlogSeq === null || lastSeq >= backlogSeq) set({ since: runOrder.length })
    }
    if (options?.fresh) {
      void fetchLastSeq().then((seq) => {
        backlogSeq = seq
        hideBacklog()
      })
    }
    connection = new LiveConnection({
      sink: missionSink,
      onStatus: (status) => set({ status }),
      onBatch: hideBacklog,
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

/** `?replay` in the address keeps the UI on recorded runs even with a server running. */
function forcedReplay(): boolean {
  try {
    return new URLSearchParams(window.location.search).has('replay')
  } catch {
    return false
  }
}

/** The runs the conversation shows: all of a replay, or the live runs since the last New mission. */
export function useVisibleRunIds(): string[] {
  const since = useLiveStore((state) => (state.active ? state.since : 0))
  const runOrder = useMissionStore((state) => state.mission.runOrder)
  return useMemo(() => (since === 0 ? runOrder : runOrder.slice(since)), [runOrder, since])
}

/** A mission is open: a recording is loaded, or the live session has a run since New mission. */
export function useHasMission(): boolean {
  const replay = usePlayerStore((state) => state.fixture !== null)
  const live = useLiveStore((state) => state.active)
  const since = useLiveStore((state) => state.since)
  const runs = useMissionStore((state) => state.mission.runOrder.length)
  return live ? runs > since : replay
}

/** Opens a recorded run: leaves the live stream first, so the two never write the store at once. */
export function openRecording(name: string, options?: { autoplay?: boolean }): void {
  useLiveStore.getState().disconnect()
  usePlayerStore.getState().load(name, options)
}

/** "New mission": live when a server is there, otherwise the replay's empty page. */
export function newMission(): void {
  const live = useLiveStore.getState()
  if (live.available) {
    if (live.active) live.startMission()
    else live.connect({ fresh: true })
  } else {
    usePlayerStore.getState().unload()
  }
}

if (import.meta.hot) {
  import.meta.hot.dispose(() => connection?.stop())
}
