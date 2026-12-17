import { describe, expect, it, vi } from 'vitest'
import type { UiEvent } from '../events/types.ts'
import { BATCH_MS, LiveConnection, probeLiveServer, testDroneConnection, type StreamLike } from './live.ts'

class FakeStream implements StreamLike {
  onopen: StreamLike['onopen'] = null
  onmessage: StreamLike['onmessage'] = null
  onerror: StreamLike['onerror'] = null
  readyState = 0
  closed = false
  close() {
    this.closed = true
    this.readyState = 2
  }
  send(event: object) {
    this.onmessage?.({ data: JSON.stringify(event) } as MessageEvent<string>)
  }
}

/** Long enough for a batch to be delivered. */
const batched = () => new Promise((resolve) => setTimeout(resolve, BATCH_MS * 2))

function setup() {
  const pushed: UiEvent[][] = []
  const statuses: string[] = []
  let stream: FakeStream | undefined
  const connection = new LiveConnection({
    sink: { push: (events) => pushed.push([...events]), replace: () => {} },
    onStatus: (status) => statuses.push(status),
    open: (url) => {
      expect(url).toBe('/api/ui/stream')
      stream = new FakeStream()
      return stream
    },
  })
  connection.start()
  return { connection, pushed, statuses, stream: () => stream! }
}

const session = { seq: 1, t: 0, type: 'session.started', schemaVersion: 1, mode: 'sim', limits: { maxAltitudeCm: 250, minBatteryPct: 20 } }
const notice = { seq: 2, t: 5, type: 'system.notice', level: 'info', text: 'hello' }

describe('LiveConnection', () => {
  it('delivers events that arrive one message at a time in one batch', async () => {
    const { pushed, stream } = setup()
    stream().send(session)
    await Promise.resolve() // a browser runs microtasks between two messages
    stream().send(notice)
    expect(pushed).toEqual([])
    await batched()
    expect(pushed).toHaveLength(1)
    expect(pushed[0].map((event) => event.seq)).toEqual([1, 2])
  })

  it('skips events it does not know instead of dropping the stream', async () => {
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => {})
    const { pushed, stream } = setup()
    stream().send({ seq: 1, t: 0, type: 'from.the.future' })
    stream().send(notice)
    await batched()
    expect(pushed.flat().map((event) => event.type)).toEqual(['system.notice'])
    warn.mockRestore()
  })

  it('reports connecting, open, reconnecting, and closed', () => {
    const { connection, statuses, stream } = setup()
    stream().onopen?.(new Event('open'))
    stream().onerror?.(new Event('error'))
    connection.stop()
    expect(statuses).toEqual(['connecting', 'open', 'reconnecting', 'closed'])
    expect(stream().closed).toBe(true)
  })

  it('opens a new stream, resuming after the last event, when the browser gives up', () => {
    vi.useFakeTimers()
    const urls: string[] = []
    let stream: FakeStream | undefined
    const connection = new LiveConnection({
      sink: { push: () => {}, replace: () => {} },
      open: (url) => {
        urls.push(url)
        return (stream = new FakeStream())
      },
      retryMs: 100,
    })
    connection.start()
    stream!.onmessage?.({ data: JSON.stringify(notice), lastEventId: 'abc:2' } as MessageEvent<string>)
    stream!.readyState = 2
    stream!.onerror?.(new Event('error'))
    expect(connection.current).toBe('reconnecting')
    vi.advanceTimersByTime(100)
    expect(urls).toEqual(['/api/ui/stream', '/api/ui/stream?lastEventId=abc%3A2'])
    connection.stop()
    vi.useRealTimers()
  })

  it('reports each batch after the sink has it', async () => {
    const order: string[] = []
    let stream: FakeStream | undefined
    const connection = new LiveConnection({
      sink: { push: () => order.push('push'), replace: () => {} },
      onBatch: (events) => order.push(`batch ${events.length}`),
      open: () => (stream = new FakeStream()),
    })
    connection.start()
    stream!.send(session)
    stream!.send(notice)
    await batched()
    expect(order).toEqual(['push', 'batch 2'])
  })

  it('drops events that arrive after it stopped', async () => {
    const { connection, pushed, stream } = setup()
    stream().send(session)
    connection.stop()
    await batched()
    expect(pushed).toEqual([])
  })
})

describe('probeLiveServer', () => {
  const answer = (status: number, body: unknown) =>
    (async () => new Response(JSON.stringify(body), { status })) as unknown as typeof fetch

  it('is true only for a flight server answer', async () => {
    expect(await probeLiveServer(100, answer(200, { session: 'abc', events: [] }))).toBe(true)
    expect(await probeLiveServer(100, answer(200, { hello: 1 }))).toBe(false)
    expect(await probeLiveServer(100, answer(502, {}))).toBe(false)
    const failing = (async () => {
      throw new Error('offline')
    }) as unknown as typeof fetch
    expect(await probeLiveServer(100, failing)).toBe(false)
  })
})

describe('testDroneConnection', () => {
  it('posts a connection check to the local backend and returns the result', async () => {
    const checked = { ok: true, message: 'Aircraft replied and telemetry is arriving. Battery 76%.' }
    const fetcher = vi.fn(async () => Response.json(checked))
    expect(await testDroneConnection(100, fetcher)).toEqual(checked)
    expect(fetcher).toHaveBeenCalledWith('/api/ui/connection/test', {
      method: 'POST',
      signal: expect.any(AbortSignal),
    })
  })

  it('reports the backend reason when the aircraft cannot be reached', async () => {
    const failed = { ok: false, message: "Join the aircraft's Wi-Fi and test again." }
    const fetcher = async () => Response.json(failed, { status: 409 })
    expect(await testDroneConnection(100, fetcher)).toEqual(failed)
  })

  it('reports when the flight server is unreachable', async () => {
    const fetcher = async () => { throw new Error('offline') }
    expect(await testDroneConnection(100, fetcher)).toEqual({
      ok: false,
      message: 'Could not reach the flight server.',
    })
  })
})
