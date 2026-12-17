import type { DroneReading } from '../events/types.ts'

export const DRONE_PATH = '/api/ui/drone'

/** The connected drone's latest reading, or null when the flight server does not answer. */
export async function fetchDroneReading(timeoutMs = 2000, fetcher: typeof fetch = fetch): Promise<DroneReading | null> {
  const controller = new AbortController()
  const timer = setTimeout(() => controller.abort(), timeoutMs)
  try {
    const response = await fetcher(DRONE_PATH, { signal: controller.signal })
    if (!response.ok) return null
    const body = (await response.json()) as Partial<DroneReading> | null
    return body && typeof body.fresh === 'boolean' && body.state ? (body as DroneReading) : null
  } catch {
    return null
  } finally {
    clearTimeout(timer)
  }
}
