import { parseEventLine } from '../events/parse.ts'
import type { ThinkingEffort, UiEvent } from '../events/types.ts'
import type { EventSink } from './types.ts'

/**
 * The live event stream from the flight server (server/src/drone_harness/api/bridge.py), read
 * with Server-Sent Events. Events go to the same EventSink as a replay, so the UI cannot tell
 * the two apart.
 *
 * EventSource reconnects by itself and sends the last event id, so the server resumes where the
 * stream broke. If the server restarted, it starts over with `session.started`, which resets
 * the UI's state. Events are collected for a few milliseconds and delivered in batches, so the
 * backlog a fresh connection receives is applied in a few store updates instead of thousands.
 */

/** Paths are relative: the Vite dev server proxies /api to the flight server (vite.config.ts). */
export const STREAM_PATH = '/api/ui/stream'
export const EVENTS_PATH = '/api/ui/events'
export const COMMAND_PATH = '/api/ui/command'

export type LiveStatus = 'connecting' | 'open' | 'reconnecting' | 'closed'

/** The part of EventSource this module uses, so tests can pass a fake. */
export interface StreamLike {
  onopen: ((event: Event) => void) | null
  onmessage: ((event: MessageEvent<string>) => void) | null
  onerror: ((event: Event) => void) | null
  readonly readyState: number
  close(): void
}

export type StreamFactory = (url: string) => StreamLike

const CLOSED = 2

/** How long events collect before they are delivered: about one screen frame. */
export const BATCH_MS = 16

export class LiveConnection {
  private stream: StreamLike | null = null
  private pending: UiEvent[] = []
  private batchTimer: ReturnType<typeof setTimeout> | undefined
  private status: LiveStatus = 'closed'
  private readonly sink: EventSink
  private readonly onStatus: (status: LiveStatus) => void
  private readonly onBatch: (events: readonly UiEvent[]) => void
  private readonly open: StreamFactory
  private readonly url: string
  private readonly retryMs: number
  private retry: ReturnType<typeof setTimeout> | undefined
  /** The last event id seen ("<session>:<seq>"), so a fresh stream resumes after it. */
  private lastId = ''

  constructor(options: {
    sink: EventSink
    onStatus?: (status: LiveStatus) => void
    /** Called after each batch reaches the sink. The first batch holds the backlog. */
    onBatch?: (events: readonly UiEvent[]) => void
    open?: StreamFactory
    url?: string
    /** Wait before opening a new stream after the browser gave up on one. */
    retryMs?: number
  }) {
    this.sink = options.sink
    this.onStatus = options.onStatus ?? (() => {})
    this.onBatch = options.onBatch ?? (() => {})
    this.open = options.open ?? ((url) => new EventSource(url))
    this.url = options.url ?? STREAM_PATH
    this.retryMs = options.retryMs ?? 2000
  }

  get current(): LiveStatus {
    return this.status
  }

  start(): void {
    if (this.stream) return
    this.setStatus('connecting')
    this.connect()
  }

  private connect(): void {
    const url = this.lastId ? `${this.url}?lastEventId=${encodeURIComponent(this.lastId)}` : this.url
    const stream = this.open(url)
    this.stream = stream
    stream.onopen = () => this.setStatus('open')
    stream.onmessage = (message) => {
      if (message.lastEventId) this.lastId = message.lastEventId
      this.receive(message.data)
    }
    stream.onerror = () => {
      if (this.stream !== stream) return
      this.setStatus('reconnecting')
      if (stream.readyState !== CLOSED) return // the browser retries on its own
      // It gives up when the server is down and the dev proxy answers with an error page, so
      // open a new stream after a pause. It resumes after the last event seen.
      stream.close()
      clearTimeout(this.retry)
      this.retry = setTimeout(() => {
        if (this.stream === stream) this.connect()
      }, this.retryMs)
    }
  }

  stop(): void {
    clearTimeout(this.retry)
    clearTimeout(this.batchTimer)
    this.batchTimer = undefined
    this.stream?.close()
    this.stream = null
    this.pending = []
    this.setStatus('closed')
  }

  private receive(data: string): void {
    let event: UiEvent
    try {
      event = parseEventLine(data)
    } catch (error) {
      // An event this UI does not know: skip it rather than drop the connection.
      console.warn('Ignoring an event from the flight server:', error)
      return
    }
    this.pending.push(event)
    // A timer, not a microtask: the browser runs microtasks after every message, which would
    // deliver the backlog one event at a time and redraw the screen thousands of times.
    this.batchTimer ??= setTimeout(() => this.flush(), BATCH_MS)
  }

  private flush(): void {
    this.batchTimer = undefined
    if (!this.stream || this.pending.length === 0) return
    const batch = this.pending
    this.pending = []
    this.sink.push(batch)
    this.onBatch(batch)
  }

  private setStatus(status: LiveStatus): void {
    if (status === this.status) return
    this.status = status
    this.onStatus(status)
  }
}

/**
 * The server's latest event seq: what a new stream's backlog runs up to. Null on any error or
 * after `timeoutMs`.
 */
export async function fetchLastSeq(timeoutMs = 1500, fetcher: typeof fetch = fetch): Promise<number | null> {
  const controller = new AbortController()
  const timer = setTimeout(() => controller.abort(), timeoutMs)
  try {
    const response = await fetcher(`${EVENTS_PATH}?after=${Number.MAX_SAFE_INTEGER}`, { signal: controller.signal })
    if (!response.ok) return null
    const body: unknown = await response.json()
    const lastSeq = typeof body === 'object' && body !== null && 'lastSeq' in body ? body.lastSeq : null
    return typeof lastSeq === 'number' ? lastSeq : null
  } catch {
    return null
  } finally {
    clearTimeout(timer)
  }
}

/** Whether a flight server answers on this origin. Resolves false on any error or after `timeoutMs`. */
export async function probeLiveServer(timeoutMs = 1500, fetcher: typeof fetch = fetch): Promise<boolean> {
  const controller = new AbortController()
  const timer = setTimeout(() => controller.abort(), timeoutMs)
  try {
    // A huge `after` asks for no events: only whether the server is there.
    const response = await fetcher(`${EVENTS_PATH}?after=${Number.MAX_SAFE_INTEGER}`, { signal: controller.signal })
    if (!response.ok) return false
    const body: unknown = await response.json()
    return typeof body === 'object' && body !== null && 'session' in body && 'events' in body
  } catch {
    return false
  } finally {
    clearTimeout(timer)
  }
}

/**
 * The server's default thinking level. A saved mission's log does not carry it, and its message
 * box still offers a thinking level. Undefined without an LLM or on any error.
 */
export async function fetchServerThinking(fetcher: typeof fetch = fetch): Promise<ThinkingEffort | undefined> {
  try {
    const response = await fetcher(`${EVENTS_PATH}?after=${Number.MAX_SAFE_INTEGER}`)
    const body = (await response.json()) as { thinking?: ThinkingEffort | null }
    return body.thinking ?? undefined
  } catch {
    return undefined
  }
}

export interface ConnectionTestResult {
  ok: boolean
  message: string
}

export async function testDroneConnection(timeoutMs = 20_000, fetcher: typeof fetch = fetch): Promise<ConnectionTestResult> {
  const controller = new AbortController()
  const timer = setTimeout(() => controller.abort(), timeoutMs)
  try {
    const response = await fetcher('/api/ui/connection/test', { method: 'POST', signal: controller.signal })
    const result: unknown = await response.json()
    if (typeof result === 'object' && result !== null && 'ok' in result && 'message' in result &&
        typeof result.ok === 'boolean' && typeof result.message === 'string') {
      return { ok: response.ok && result.ok, message: result.message }
    }
    return { ok: false, message: 'The flight server could not run the connection test.' }
  } catch {
    return {
      ok: false,
      message: controller.signal.aborted ? 'The connection test timed out. Try again.' : 'Could not reach the flight server.',
    }
  } finally {
    clearTimeout(timer)
  }
}
