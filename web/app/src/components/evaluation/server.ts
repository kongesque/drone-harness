import { useEffect, useState } from 'react'
import { createLiveChannel } from '@/commands/live'
import type { ClientMessage } from '@/events/types'
import { isNotFoundError } from '@/sources/evaluation'

const RETRY_MS = 4000

/** Evaluation requests go to the flight server, even while a saved mission is open behind the page. */
const server = createLiveChannel()

export async function request(message: ClientMessage): Promise<string | null> {
  const result = await server.send(message)
  return result && !result.accepted ? (result.reason ?? 'The request was not sent.') : null
}

/** How often a run still going is asked for, and results that another program may be writing. */
export const LIVE_MS = 2000
export const RESULTS_MS = 10_000

/**
 * Loads what `key` names, and again after the milliseconds `again` gives; null when the answer can
 * no longer change. Pass functions defined once, outside the component, so the polling does not
 * restart.
 */
export function usePolled<T>(key: string, load: (key: string) => Promise<T>, again: (value: T) => number | null) {
  const [state, setState] = useState<{ key: string; value?: T; error?: string }>({ key })
  // Bumped to load again now, after the page changed something (a run started).
  const [nonce, setNonce] = useState(0)
  useEffect(() => {
    let disposed = false
    let next: ReturnType<typeof setTimeout> | undefined
    async function poll() {
      try {
        const value = await load(key)
        if (disposed) return
        setState({ key, value })
        const wait = again(value)
        if (wait !== null) next = setTimeout(() => void poll(), wait)
      } catch (error) {
        if (disposed) return
        const missing = isNotFoundError(error)
        setState((s) => ({
          key,
          value: !missing && s.key === key ? s.value : undefined,
          error: error instanceof Error ? error.message : String(error),
        }))
        if (!missing) next = setTimeout(() => void poll(), RETRY_MS)
      }
    }
    void poll()
    return () => {
      disposed = true
      clearTimeout(next)
    }
  }, [key, load, again, nonce])
  const reload = () => setNonce((n) => n + 1)
  return { ...(state.key === key ? state : { key }), reload }
}
