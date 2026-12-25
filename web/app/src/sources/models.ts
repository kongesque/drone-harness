import type { ModelSetup } from '../events/types.ts'

export const MODELS_PATH = '/api/ui/models'

/** The model providers and their models, or null when the flight server does not answer. */
export async function fetchModels(timeoutMs = 4000, fetcher: typeof fetch = fetch): Promise<ModelSetup | null> {
  const controller = new AbortController()
  const timer = setTimeout(() => controller.abort(), timeoutMs)
  try {
    const response = await fetcher(MODELS_PATH, { signal: controller.signal })
    if (!response.ok) return null
    const body = (await response.json()) as Partial<ModelSetup> | null
    return body && Array.isArray(body.providers) && Array.isArray(body.presets) ? (body as ModelSetup) : null
  } catch {
    return null
  } finally {
    clearTimeout(timer)
  }
}
