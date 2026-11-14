/**
 * The models a run can use. The demo model is chosen by a bake-off, so this is a short list of
 * candidates, not a catalog. `id` is what the backend receives in `run.start`.
 */
export interface ModelChoice {
  id: string
  label: string
}

export const MODELS: readonly ModelChoice[] = [
  { id: 'claude-fable-5-2', label: 'Fable 5.2' },
  { id: 'claude-opus-5-5', label: 'Opus 5.5' },
  { id: 'claude-sonnet-5-5', label: 'Sonnet 5.5' },
  { id: 'claude-haiku-5-5', label: 'Haiku 5.5' },
]

export const DEFAULT_MODEL_ID = MODELS[0].id

export function modelLabel(id: string): string {
  return MODELS.find((model) => model.id === id)?.label ?? id
}
