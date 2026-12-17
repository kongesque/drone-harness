import { describe, expect, it } from 'vitest'
import { createLiveChannel } from './live.ts'

describe('live command channel', () => {
  it('posts the message and reports acceptance', async () => {
    const calls: [string, RequestInit | undefined][] = []
    const channel = createLiveChannel((async (url: string, init?: RequestInit) => {
      calls.push([url, init])
      return new Response(JSON.stringify({ accepted: true }), { status: 202 })
    }) as unknown as typeof fetch)
    expect(await channel.send({ type: 'safety.stop', action: 'hold' })).toEqual({ accepted: true })
    expect(calls[0][0]).toBe('/api/ui/command')
    expect(calls[0][1]?.method).toBe('POST')
    expect(JSON.parse(String(calls[0][1]?.body))).toEqual({ type: 'safety.stop', action: 'hold' })
  })

  it("passes on the server's reason for declining", async () => {
    const channel = createLiveChannel((async () =>
      new Response(JSON.stringify({ accepted: false, reason: 'The drone is holding.' }), { status: 409 })) as unknown as typeof fetch)
    expect(await channel.send({ type: 'safety.release' })).toEqual({ accepted: false, reason: 'The drone is holding.' })
  })

  it('says when the server cannot be reached or answers without a reason', async () => {
    const offline = createLiveChannel((async () => {
      throw new TypeError('fetch failed')
    }) as unknown as typeof fetch)
    expect(await offline.send({ type: 'safety.release' })).toMatchObject({ accepted: false, reason: expect.stringContaining('reach') })
    const broken = createLiveChannel((async () => new Response('Bad gateway', { status: 502 })) as unknown as typeof fetch)
    expect(await broken.send({ type: 'safety.release' })).toEqual({ accepted: false, reason: 'Could not reach the flight server.' })
    const failing = createLiveChannel((async () => new Response('Oops', { status: 500 })) as unknown as typeof fetch)
    expect(await failing.send({ type: 'safety.release' })).toEqual({ accepted: false, reason: 'The flight server answered 500.' })
  })
})
