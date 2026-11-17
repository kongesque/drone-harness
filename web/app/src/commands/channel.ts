import type { ClientMessage } from '@/events'

/**
 * Where the UI's requests go (UI to backend). The UI asks, and the backend decides: nothing
 * here changes what the UI shows. Only the events that come back do.
 *
 * With a flight server running, the live channel (live.ts) is registered here. Without one, the
 * replay stand-in (replayEcho.ts) answers instead.
 */

/** A channel may say a request was not accepted, and why, so the UI can tell the user. */
export interface SendResult {
  accepted: boolean
  reason?: string
}

/** The live channel answers asynchronously, after the server replies; the replay stand-in at once. */
export type SendOutcome = SendResult | void | Promise<SendResult | void>

export interface CommandChannel {
  send(message: ClientMessage): SendOutcome
}

const NOWHERE: CommandChannel = {
  send: () => ({ accepted: false, reason: 'Not connected to a backend.' }),
}

let channel: CommandChannel = NOWHERE

/** Registers the active channel. Returns a function that unregisters it. */
export function setCommandChannel(next: CommandChannel): () => void {
  channel = next
  return () => {
    if (channel === next) channel = NOWHERE
  }
}

export function sendCommand(message: ClientMessage): SendOutcome {
  return channel.send(message)
}
