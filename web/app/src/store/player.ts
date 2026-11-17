import { create } from 'zustand'
import type { UiEvent } from '@/events'
import { FixturePlayer, type PlayerSnapshot } from '@/sources/player'
import { missionSink } from './mission'

/**
 * A saved mission's event log, shown in the mission store as it finished. The flight server sends
 * the log when a saved mission is opened (see openChat); nothing is played back over time.
 */
export interface PlayerStore extends PlayerSnapshot {
  /** The open log, "chat:<id>" for a saved mission, or null. */
  fixture: string | null
  /** Opens a log that is already in memory (a saved mission), showing it finished. */
  loadEvents: (key: string, events: readonly UiEvent[]) => void
  /** Clears the mission, as for a new mission. */
  unload: () => void
  seek: (ms: number) => void
}

/** Exported for tests and dev tools. Components should use `usePlayerStore`. */
export const fixturePlayer = new FixturePlayer(missionSink, (snapshot) => usePlayerStore.setState(snapshot))

export const usePlayerStore = create<PlayerStore>()((set, get) => ({
  ...fixturePlayer.snapshot,
  fixture: null,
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
  seek: (ms) => fixturePlayer.seek(ms),
}))
