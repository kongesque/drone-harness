import type { ModelInfo, ModelSetup, ThinkingEffort } from '@/events/types'

/** One word each for the models this project flies most: the menu's button shares the message box. */
const SHORT: Record<string, string> = {
  'deepseek-flash': 'Flash',
  'deepseek-v4-pro': 'Pro',
  'ollama/gemma4:e4b-it-qat': 'Gemma',
}

/** A model's name for a small space: no maker in front, and no build after a local model's size. */
export function shortName({ id, name }: Pick<ModelInfo, 'id' | 'name'>): string {
  return SHORT[id] ?? name.replace(/^.*\//, '').replace(/^[^:]+: /, '').replace(/^([^:]+:[^-]+)-.*$/, '$1')
}

const LEVEL: Record<ThinkingEffort, string> = {
  instant: 'Instant',
  auto: 'Auto',
  low: 'Low',
  medium: 'Medium',
  high: 'High',
  on: 'On',
  max: 'Max',
}

/** A thinking level in words. Next to a plain "On", no thinking is "Off". */
export function levelLabel(level: ThinkingEffort, levels: readonly ThinkingEffort[]): string {
  return level === 'instant' && levels.includes('on') ? 'Off' : LEVEL[level]
}

/** The providers with models turned on, each with only those. */
export function offered(setup: ModelSetup): { id: string; name: string; models: ModelInfo[] }[] {
  return setup.providers
    .map(({ id, name, models }) => ({ id, name, models: models.filter((model) => model.on) }))
    .filter(({ models }) => models.length > 0)
}

const find = (setup: ModelSetup, id: string | null) =>
  offered(setup)
    .flatMap(({ models }) => models)
    .find((model) => model.id === id)

/** The model the next request plans with, and how much it thinks. Null without any model. */
export function nextModel(
  setup: ModelSetup,
  model: string | null,
  thinking: ThinkingEffort | null,
): { model: ModelInfo; thinking: ThinkingEffort } | null {
  const chosen = find(setup, model) ?? find(setup, setup.default)
  if (!chosen) return null
  return { model: chosen, thinking: thinking && chosen.thinking.includes(thinking) ? thinking : chosen.usual }
}

/** What was chosen in the message box, without what the server would not take. */
export function keepOffered(setup: ModelSetup | null, model: string | null, thinking: ThinkingEffort | null) {
  if (!setup) return { model, thinking }
  const next = nextModel(setup, model, thinking)
  return {
    model: next?.model.id === model ? model : null,
    thinking: next?.thinking === thinking ? thinking : null,
  }
}
