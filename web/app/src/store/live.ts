import { useEffect, useMemo, useState } from 'react'
import { visibleRunIds } from '@/lib/status'
import { fetchChat } from '@/sources/chats'
import { fetchDroneReading } from '@/sources/drone'
import { sendCommand } from '@/commands/channel'
import { create } from 'zustand'
import type { UiEvent } from '@/events'
import type { Mode } from '@/events/types'
import { LiveConnection, fetchLastSeq, probeLiveServer, type LiveStatus } from '@/sources/live'
import { startNewChat, useChatsStore } from './chats'
import { modelChoice, panelOpensItself, rememberedFlightMode, useLayoutStore } from './layout'
import { missionSink, useMissionStore } from './mission'
import { useModelsStore } from './models'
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
  /** Runs before this index belong to an earlier mission and are not shown. */
  since: number
  detect: () => Promise<boolean>
  /**
   * Follows the live stream. The backlog it starts with is the session so far; with `fresh`
   * its runs are hidden, for New mission. Without, they show, as after a page reload, all at
   * once: until the backlog has arrived, what was on screen stays there.
   */
  connect: (options?: { fresh?: boolean; onLoaded?: () => void }) => void
  disconnect: () => void
  /** Shows the New mission page and keeps the stream open. */
  startMission: () => void
}

let connection: LiveConnection | null = null
let holdTimer: ReturnType<typeof setTimeout> | undefined

const OPEN_TIMEOUT_MS = 10_000
/** How long the page before stays on screen while a mission opens, before a loading circle takes over. */
const LATE_MS = 400
/** The longest a backlog is held back, so a slow one never hides for long what the drone is doing. */
const HOLD_MS = 1500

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
    if (available) void useModelsStore.getState().load()
    return available
  },
  connect: (options) => {
    if (get().active) return
    // The backlog so far, or null once events go straight to the screen.
    let held: UiEvent[] | null = options?.fresh ? null : []
    const show = () => {
      clearTimeout(holdTimer)
      const events = held ?? []
      held = null
      usePlayerStore.getState().unload()
      // A new stream starts with session.started, which rebuilds the mission from the server.
      missionSink.replace(events)
    }
    clearTimeout(holdTimer)
    if (held) holdTimer = setTimeout(show, HOLD_MS)
    else show()
    // The backlog can take several batches. For a fresh mission, hide every run until it has
    // arrived, then hide just the runs it held. `onLoaded` runs once, when it has all arrived.
    let backlogSeq: number | null | undefined
    let loaded = false
    const hideBacklog = () => {
      if (backlogSeq === undefined) return
      const lastSeq = held ? (held.at(-1)?.seq ?? 0) : useMissionStore.getState().mission.lastSeq
      if (backlogSeq !== null && lastSeq < backlogSeq) return
      if (held) show()
      const { runOrder } = useMissionStore.getState().mission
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
      sink: {
        push: (events) => {
          if (held) held.push(...events)
          else missionSink.push(events)
        },
        replace: missionSink.replace,
      },
      onStatus: (status) => set({ status }),
      onBatch: (batch) => {
        hideBacklog()
        // The server named a saved mission: show the name in the sidebar and top bar. The list
        // is fetched again rather than patched, since the server's copy wins over an old event.
        if (batch.some((event) => event.type === 'chat.titled')) void useChatsStore.getState().refresh()
      },
    })
    set({ active: true, since: options?.fresh ? HIDE_ALL : 0 })
    connection.start()
  },
  disconnect: () => {
    clearTimeout(holdTimer)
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

const SERVER_DRONE_POLL_MS = 3000

/**
 * The server flies the real drone, so the panel can show its camera. While following the
 * live stream that is the session's mode. Over a saved mission the stream is closed (after opening
 * an old mission by its address, it was never open), and the mission on screen says nothing about
 * what flies now, so the server is asked directly. The question sends nothing to the drone.
 */
export function useLiveDrone(): boolean {
  const active = useLiveStore((state) => state.active)
  const available = useLiveStore((state) => state.available === true)
  const sessionReal = useMissionStore((state) => state.mission.session?.mode === 'real')
  const [serverReal, setServerReal] = useState(false)
  const ask = !active && available
  useEffect(() => {
    if (!ask) return
    let disposed = false
    let next: ReturnType<typeof setTimeout> | undefined
    async function poll() {
      const reading = await fetchDroneReading()
      if (disposed) return
      // An unanswered question keeps the last answer: a slow moment is not a change of drone.
      if (reading) setServerReal(reading.source === 'tt')
      next = setTimeout(() => void poll(), SERVER_DRONE_POLL_MS)
    }
    void poll()
    return () => {
      disposed = true
      clearTimeout(next)
    }
  }, [ask])
  return active ? sessionReal : ask && serverReal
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
  // A mission that is still opening must not take the page back.
  useChatsStore.setState({ opening: null, openingLate: false })
  // Back to the side that was chosen, after a mission on screen showed its own (openChat). A server
  // on the real drone stays there.
  if (!live.active || useMissionStore.getState().mission.session?.mode !== 'real') {
    useLayoutStore.getState().setFlightMode(rememberedFlightMode())
  }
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
 * Starts a new mission with its first instruction, typed or a quick flight, with the model and the
 * Drone | Simulator choice on the page. The server is told again that the mission is new: it
 * declines that while a run is going, so "New mission" chosen during a flight would otherwise add
 * this run to the mission before it. Resolves with the reason when declined.
 */
export async function startRun(instruction: string): Promise<string | null> {
  const fresh = await sendCommand({ type: 'chat.new' })
  if (fresh && !fresh.accepted) return fresh.reason ?? 'The request was not sent.'
  const result = await sendCommand({
    type: 'run.start',
    instruction,
    strategy: 'llm_replan',
    mode: useLayoutStore.getState().flightMode,
    ...modelChoice(),
  })
  return result && !result.accepted ? (result.reason ?? 'The request was not sent.') : null
}

/**
 * Opens a saved mission. The one the server is still adding to opens live, so you can keep
 * flying it; an earlier one opens as it was saved, finished. Resolves with a reason when
 * it could not be opened.
 *
 * What is on screen stays until the mission is there and then changes at once: clearing it first
 * would flash an empty page. `sameView` keeps the message box as it is, for a mission that
 * is already on screen.
 */
export async function openChat(id: string, { sameView = false } = {}): Promise<string | null> {
  const live = useLiveStore.getState()
  const chats = useChatsStore
  // While a loading circle is already shown (a page reload), it stays until the mission is there.
  chats.setState((s) => ({ opening: id, openError: null, openingLate: s.opening !== null && s.openingLate }))
  const late = setTimeout(() => chats.setState((s) => (s.opening === id ? { openingLate: true } : s)), LATE_MS)
  // Always clear the loading state, whatever goes wrong.
  const close = () => {
    clearTimeout(late)
    chats.setState((s) => (s.opening === id ? { opening: null, openingLate: false } : s))
  }
  const giveUp = setTimeout(close, OPEN_TIMEOUT_MS)
  const done = (session?: { mode: Mode } | null) => {
    clearTimeout(giveUp)
    // The live mission's side is the one in use: Settings must not switch the server away from it.
    if (session && chats.getState().opening === id) useLayoutStore.getState().setFlightMode(session.mode)
    // The panel comes with the mission, so the conversation appears where it stays.
    if (chats.getState().opening === id) {
      if (panelOpensItself()) useLayoutStore.getState().setRightOpen(true)
      chats.setState((s) => ({ shown: s.shown + 1, opened: s.opened + (sameView ? 0 : 1) }))
    }
    close()
  }
  if (live.available && chats.getState().current === id) {
    if (live.active) {
      useLiveStore.setState({ since: 0 })
      done(useMissionStore.getState().mission.session)
    } else {
      live.connect({ onLoaded: () => done(useMissionStore.getState().mission.session) })
    }
    return null
  }
  try {
    const chat = await fetchChat(id)
    // Another mission was chosen while this one loaded: leave the screen to it.
    if (chats.getState().opening !== id) return null
    useLiveStore.getState().disconnect()
    // A hold or a landing in its log is over: shown now, it would read as what the drone is doing.
    const events = chat.events.filter((event) => event.type !== 'safety.state')
    usePlayerStore.getState().loadEvents(`chat:${id}`, events)
    done()
    return null
  } catch (error) {
    return error instanceof Error ? error.message : 'The mission could not be opened.'
  } finally {
    clearTimeout(giveUp)
    close()
  }
}

if (import.meta.hot) {
  import.meta.hot.dispose(() => connection?.stop())
}
