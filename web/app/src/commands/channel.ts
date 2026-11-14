import type { ClientMessage } from '@/events'

/**
 * Where the UI's requests go (UI to backend). The UI asks, and the backend decides: nothing
 * here changes what the UI shows. Only the events that come back do.
 *
 * Until a live connection exists, the replay stand-in (replayEcho.ts) is registered here, and
 * later the live socket takes its place.
 */

/** A channel may say a request was not accepted, and why, so the UI can tell the user. */
export interface SendResult {
  accepted: boolean
  reason?: string
}

export interface CommandChannel {
  send(message: ClientMessage): SendResult | void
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

export function sendCommand(message: ClientMessage): SendResult | void {
  return channel.send(message)
}
