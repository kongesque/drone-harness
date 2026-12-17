import type { ClientMessage } from '@/events'
import { COMMAND_PATH } from '@/sources/live'
import type { CommandChannel, SendResult } from './channel.ts'

/**
 * Requests to the flight server: one POST per ClientMessage. The server answers 202 when it
 * accepted the request and 409 with a reason when it did not (busy, holding, nothing to approve).
 * What actually happens arrives as events on the live stream, never from this answer.
 */
export function createLiveChannel(fetcher: typeof fetch = (...args) => fetch(...args)): CommandChannel {
  return {
    async send(message: ClientMessage): Promise<SendResult> {
      let response: Response
      try {
        response = await fetcher(COMMAND_PATH, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(message),
        })
      } catch {
        return { accepted: false, reason: 'Could not reach the flight server.' }
      }
      if (response.ok) return { accepted: true }
      let reason: string | undefined
      try {
        const body = (await response.json()) as { reason?: unknown; error?: unknown }
        reason = typeof body.reason === 'string' ? body.reason : typeof body.error === 'string' ? body.error : undefined
      } catch {
        // No JSON body (a proxy error page, say).
      }
      // 502 to 504 come from the proxy in front of a flight server that is not there.
      const gone = response.status >= 502 && response.status <= 504
      return {
        accepted: false,
        reason: reason ?? (gone ? 'Could not reach the flight server.' : `The flight server answered ${response.status}.`),
      }
    },
  }
}
