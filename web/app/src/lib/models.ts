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
  // Runs on the flight server's computer with Ollama: no internet and no API key.
  { id: 'ollama/gemma4:e4b-it-qat', name: 'gemma4:e4b (local)', short: 'Gemma' },
]
