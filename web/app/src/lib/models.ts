/** The models the message box offers. The flight server accepts the same ids (planner/llm.py). */
export interface ModelOption {
  /** The full name, listed in the menu. */
  name: string
  /** The one word on the menu's button, which shares the message box with other controls. */
  short: string
  /** The id requests and `session.started` use. */
  id: string
}

export const MODELS: readonly ModelOption[] = [
  { id: 'deepseek-flash', name: 'deepseek-v4.1-flash', short: 'Flash' },
  { id: 'deepseek-v4-pro', name: 'deepseek-v4-pro', short: 'Pro' },
]

/** The name to show for an id the server reports: a local model by its name in Ollama. */
export function modelName(id: string): string {
  return MODELS.find((model) => model.id === id)?.name ?? id.replace(/^ollama\//, '')
}
