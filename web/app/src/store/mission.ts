import { create } from 'zustand'
import { createInitialState, reduceAll, type MissionState, type UiEvent } from '@/events'
import type { EventSink } from '@/sources/types'

/**
 * The single source of truth the UI renders. It holds the MissionState produced by the
 * pure reducer. Components subscribe to narrow slices (`s => s.mission.runs[id].tasks`):
 * the reducer shares unchanged branches, so a telemetry sample re-renders only the
 * components that read telemetry.
 */
export interface MissionStore {
  mission: MissionState
  push: (events: readonly UiEvent[]) => void
  replace: (events: readonly UiEvent[]) => void
}

export const useMissionStore = create<MissionStore>()((set) => ({
  mission: createInitialState(),
  push: (events) => set((state) => ({ mission: reduceAll(events, state.mission) })),
  replace: (events) => set({ mission: reduceAll(events) }),
}))

/** What event sources write to. */
export const missionSink: EventSink = {
  push: (events) => useMissionStore.getState().push(events),
  replace: (events) => useMissionStore.getState().replace(events),
}
