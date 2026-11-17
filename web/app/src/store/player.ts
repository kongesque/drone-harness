import { create } from 'zustand'
import type { UiEvent } from '@/events'
import { FixturePlayer, type PlayerSnapshot } from '@/sources/player'
import { loadFixture } from '@/sources/fixtures'
import { missionSink } from './mission'

/** Position updates from the ticker are throttled so the scrubber re-renders about 12 times a second. */
const POSITION_THROTTLE_MS = 80
/** After a backgrounded tab returns, do not fast-forward through the gap. */
const MAX_FRAME_MS = 250

export interface PlayerStore extends PlayerSnapshot {
  /** The open log: a fixture name, or "chat:<id>" for a saved mission. */
  fixture: string | null
  load: (name: string, options?: { autoplay?: boolean }) => void
  /** Opens a log that is already in memory (a saved mission), showing it finished. */
  loadEvents: (key: string, events: readonly UiEvent[]) => void
  /** Clears the mission, as for a new mission. */
  unload: () => void
  play: () => void
  pause: () => void
  toggle: () => void
  restart: () => void
  seek: (ms: number) => void
  setSpeed: (speed: number) => void
}

/** Exported for tests and dev tools. Components should use `usePlayerStore`. */
export const fixturePlayer = new FixturePlayer(missionSink, (snapshot, reason) => {
  const current = usePlayerStore.getState()
  if (
    reason === 'tick' &&
    snapshot.status === current.status &&
    snapshot.speed === current.speed &&
    snapshot.index === current.index &&
    Math.abs(snapshot.position - current.position) < POSITION_THROTTLE_MS
  ) {
    return
  }
  usePlayerStore.setState(snapshot)
})

export const usePlayerStore = create<PlayerStore>()((set, get) => ({
  ...fixturePlayer.snapshot,
  fixture: null,
  load: (name, options) => {
    fixturePlayer.load(loadFixture(name))
    set({ fixture: name })
    if (options?.autoplay) {
      fixturePlayer.play()
      startTicker()
    }
  },
  loadEvents: (key, events) => {
    fixturePlayer.load(events)
    // A saved mission opens finished, like a chat: the whole conversation at once.
    fixturePlayer.seek(fixturePlayer.duration)
    set({ fixture: key })
  },
  unload: () => {
    // Already on the new-mission page: leave its pre-flight progress alone.
    if (get().fixture === null) return
    fixturePlayer.load([])
    set({ fixture: null })
  },
  play: () => {
    fixturePlayer.play()
    startTicker()
  },
  pause: () => fixturePlayer.pause(),
  toggle: () => {
    fixturePlayer.toggle()
    startTicker()
  },
  restart: () => {
    fixturePlayer.restart()
    startTicker()
  },
  seek: (ms) => fixturePlayer.seek(ms),
  setSpeed: (speed) => fixturePlayer.setSpeed(speed),
}))

// ---------------------------------------------------------------------------
// Ticker: drives the player from the display clock while it is playing.
// ---------------------------------------------------------------------------

type Frame = (time: number) => void
const schedule: (callback: Frame) => number =
  typeof requestAnimationFrame === 'function'
    ? (callback) => requestAnimationFrame(callback)
    : (callback) => setTimeout(() => callback(performance.now()), 16) as unknown as number
const cancel: (handle: number) => void =
  typeof cancelAnimationFrame === 'function'
    ? (handle) => cancelAnimationFrame(handle)
    : (handle) => clearTimeout(handle)

let handle = 0
let lastFrame = 0

function frame(now: number): void {
  const dt = Math.min(now - lastFrame, MAX_FRAME_MS)
  lastFrame = now
  fixturePlayer.tick(dt)
  handle = fixturePlayer.snapshot.status === 'playing' ? schedule(frame) : 0
}

function startTicker(): void {
  if (handle !== 0 || fixturePlayer.snapshot.status !== 'playing') return
  lastFrame = performance.now()
  handle = schedule(frame)
}

// Vite hot reload would otherwise leave an orphaned ticker running.
if (import.meta.hot) {
  import.meta.hot.dispose(() => {
    if (handle !== 0) cancel(handle)
    handle = 0
  })
}
