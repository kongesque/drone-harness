import type { ModelChoice, NextModel, ThinkingEffort } from '@/events'
import { modelName } from '@/lib/models'
import { useLayoutStore, type ResponseMode } from '@/store/layout'
import { useLiveStore } from '@/store/live'
import { useMissionStore } from '@/store/mission'

export interface ComposerModelSelection {
  /** Effective model ID for the next run (selected override or configured default). */
  id: string
  /** Display label from the active provider catalog, falling back to modelName(id). */
  label: string
  /** Whether the selected model supports Thinking mode. */
  supportsThinking: boolean
  /** Available choices for the active provider connection, including any custom configured model. */
  choices: ModelChoice[]
}

export interface NextRunConfig {
  model?: { id: string }
  thinking: false | ThinkingEffort
}

/**
 * The response mode the next natural-language request asks for: Thinking only when it is chosen
 * and the model offers it, so a model without it always gets Instant.
 */
export function nextRunThinking(
  model: Pick<NextModel, 'id' | 'supportsThinking'> | undefined,
  mode: ResponseMode,
): false | ThinkingEffort {
  return model?.supportsThinking === true && mode !== 'instant' ? mode : false
}

/**
 * Resolves the composer's effective model against the active server connection's catalog.
 * Falls back cleanly to the configured default if the user's earlier choice is not offered by
 * the active provider (for example after switching providers).
 */
export function resolveComposerModel(
  serverModel: NextModel | undefined,
  selectedModel: string | null,
): ComposerModelSelection | undefined {
  if (!serverModel) return undefined
  const rawChoices = serverModel.choices ?? []
  const choices: ModelChoice[] =
    rawChoices.length > 0
      ? rawChoices.some((choice) => choice.id === serverModel.id)
        ? rawChoices
        : [
            ...rawChoices,
            {
              id: serverModel.id,
              label: modelName(serverModel.id),
              ...(serverModel.supportsThinking ? { supportsThinking: true } : {}),
            },
          ]
      : []
  const chosen = selectedModel ? choices.find((choice) => choice.id === selectedModel) : undefined
  if (chosen) {
    return {
      id: chosen.id,
      label: chosen.label,
      supportsThinking: chosen.supportsThinking === true,
      choices,
    }
  }
  const defaultChoice = choices.find((choice) => choice.id === serverModel.id)
  return {
    id: serverModel.id,
    label: defaultChoice?.label ?? modelName(serverModel.id),
    supportsThinking: serverModel.supportsThinking === true,
    choices,
  }
}

/** Snapshot both the selected model and thinking effort together for a queued run request. */
export function nextRunConfig(
  serverModel: NextModel | undefined,
  selectedModel: string | null,
  mode: ResponseMode,
): NextRunConfig {
  const resolved = resolveComposerModel(serverModel, selectedModel)
  if (!resolved) return { thinking: false }
  return {
    model: { id: resolved.id },
    thinking: nextRunThinking(resolved, mode),
  }
}

/** Current server capability, independent of which mission's events the thread is showing. */
export function useComposerModel(): NextModel | undefined {
  const live = useLiveStore((state) => state.active)
  const archivedModel = useLiveStore((state) => state.archivedNextModel)
  const liveModel = useMissionStore((state) => state.mission.session?.model)
  return live ? liveModel : archivedModel
}

export function useResolvedComposerModel(): ComposerModelSelection | undefined {
  const serverModel = useComposerModel()
  const selectedModel = useLayoutStore((state) => state.selectedModel)
  return resolveComposerModel(serverModel, selectedModel)
}

/** Atomically reads the active composer model and thinking effort at submission time. */
export function snapshotNextRunConfig(): NextRunConfig {
  const live = useLiveStore.getState()
  const serverModel = live.active ? useMissionStore.getState().mission.session?.model : live.archivedNextModel
  const { selectedModel, responseMode } = useLayoutStore.getState()
  return nextRunConfig(serverModel, selectedModel, responseMode)
}
