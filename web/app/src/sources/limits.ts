import type { SafetyLimits } from '../events/types.ts'

export const LIMITS_PATH = '/api/ui/limits'

/** The flight limits in force, or null when the flight server does not answer. */
export async function fetchLimits(timeoutMs = 2000, fetcher: typeof fetch = fetch): Promise<SafetyLimits | null> {
  const controller = new AbortController()
  const timer = setTimeout(() => controller.abort(), timeoutMs)
  try {
    const response = await fetcher(LIMITS_PATH, { signal: controller.signal })
    if (!response.ok) return null
    const body = (await response.json()) as Partial<SafetyLimits> | null
    return body && typeof body.maxAltitudeCm === 'number' ? (body as SafetyLimits) : null
  } catch {
    return null
  } finally {
    clearTimeout(timer)
  }
}
