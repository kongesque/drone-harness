import type { RunState } from '@/events'
import { useMissionStore } from './mission'

/**
 * Subscribes to one value derived from a run. Re-renders only when that value changes
 * (compared with Object.is), so `pick` must return a primitive or a reference that the
 * reducer keeps stable, such as `run.tasks`. Never build a new object or array inside `pick`.
 */
export function useRun<T>(runId: string, pick: (run: RunState) => T): T | undefined {
  return useMissionStore((state) => {
    const run = state.mission.runs[runId]
    return run ? pick(run) : undefined
  })
}
