import { parseEvent } from '../events/parse.ts'
import type { UiEvent } from '../events/types.ts'

/**
 * Saved missions (chats) on the flight server (server/src/drone_harness/chats.py). The server
 * saves each mission's events as they happen; a saved one replays like a recording.
 */

export const CHATS_PATH = '/api/ui/chats'

export interface ChatSummary {
  id: string
  title: string
  mode: 'sim' | 'real'
  /** Seconds since the epoch. */
  created: number
  updated: number
  runs: number
  /** The last run's outcome. */
  outcome: string | null
}

export interface ChatList {
  /** False when the server keeps no missions (started without a database). */
  saving: boolean
  /** The chat new runs go into, or null until the next run opens one. */
  current: string | null
  chats: ChatSummary[]
  /** True on an evaluation server (started with --baseline): the sidebar offers Evaluation. */
  benchmark: boolean
}

export interface SavedChat extends ChatSummary {
  events: UiEvent[]
}

export async function fetchChats(fetcher: typeof fetch = fetch): Promise<ChatList> {
  const response = await fetcher(CHATS_PATH)
  if (!response.ok) throw new Error(`The flight server answered ${response.status}.`)
  const body = (await response.json()) as Partial<ChatList>
  return {
    saving: body.saving === true,
    current: body.current ?? null,
    chats: body.chats ?? [],
    benchmark: body.benchmark === true,
  }
}

export async function fetchChat(id: string, fetcher: typeof fetch = fetch): Promise<SavedChat> {
  const response = await fetcher(`${CHATS_PATH}/${encodeURIComponent(id)}`)
  if (!response.ok) throw new Error(response.status === 404 ? 'That mission no longer exists.' : `The flight server answered ${response.status}.`)
  const body = (await response.json()) as ChatSummary & { events: unknown[] }
  // Events this UI does not know are skipped, as on the live stream.
  const events: UiEvent[] = []
  for (const value of body.events) {
    try {
      events.push(parseEvent(value))
    } catch {
      // skip
    }
  }
  return { ...body, events }
}
