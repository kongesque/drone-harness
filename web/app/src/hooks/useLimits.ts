import { useEffect, useState } from 'react'
import { sendCommand } from '@/commands/channel'
import type { SafetyLimits } from '@/events/types'
import { fetchLimits } from '@/sources/limits'

/**
 * The server's flight limits, and a way to change them. Asked of the server rather than read from
 * the mission on screen, which may be a saved one with older limits.
 */
export function useLimits() {
  const [limits, setLimits] = useState<SafetyLimits | null>()
  const [problem, setProblem] = useState<string>()

  useEffect(() => {
    let disposed = false
    void fetchLimits().then((value) => !disposed && setLimits(value))
    return () => {
      disposed = true
    }
  }, [])

  const change = async (next: Partial<SafetyLimits>) => {
    setProblem(undefined)
    const result = await sendCommand({ type: 'limits.set', ...next })
    if (result && !result.accepted) setProblem(result.reason ?? 'The limit was not changed.')
    setLimits(await fetchLimits())
  }

  return { limits, problem, change }
}
