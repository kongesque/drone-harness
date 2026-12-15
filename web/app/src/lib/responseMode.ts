import type { NextModel } from '@/events'
import { useLayoutStore, type ResponseMode } from '@/store/layout'
import { useLiveStore } from '@/store/live'
import { useMissionStore } from '@/store/mission'

/**
 * The response mode the next natural-language request asks for: Thinking only when it is chosen
 * and the model offers it, so a model without it always gets Instant.
 */
export function nextRunThinking(model: NextModel | undefined, mode: ResponseMode): boolean {
  return model?.supportsThinking === true && mode === 'thinking'
}

/** Current server capability, independent of which mission's events the thread is showing. */
export function useComposerModel(): NextModel | undefined {
  const live = useLiveStore((state) => state.active)
  const archivedModel = useLiveStore((state) => state.archivedNextModel)
  const liveModel = useMissionStore((state) => state.mission.session?.model)
  return live ? liveModel : archivedModel
}

export function useNextRunThinking(): boolean {
  const model = useComposerModel()
  const mode = useLayoutStore((state) => state.responseMode)
  return nextRunThinking(model, mode)
}
