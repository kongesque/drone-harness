import { describe, expect, it } from 'vitest'
import { fetchChat, fetchChats } from './chats.ts'

const answer = (status: number, body: unknown) =>
  (async () => new Response(JSON.stringify(body), { status })) as unknown as typeof fetch

describe('saved missions', () => {
  it('lists them, with safe defaults for missing fields', async () => {
    expect(await fetchChats(answer(200, { chats: [] }))).toEqual({ saving: false, current: null, chats: [], benchmark: false })
    await expect(fetchChats(answer(502, {}))).rejects.toThrow('502')
  })

  it('says when the server is an evaluation server', async () => {
    expect((await fetchChats(answer(200, { saving: false, chats: [], benchmark: true }))).benchmark).toBe(true)
  })

  it('opens one, keeping the events this UI knows', async () => {
    const chat = await fetchChat(
      'abc',
      answer(200, {
        id: 'abc',
        title: 'Hop',
        events: [
          { type: 'session.started', seq: 1, t: 0, schemaVersion: 1, mode: 'sim', limits: { maxAltitudeCm: 250, minBatteryPct: 20 } },
          { type: 'from.the.future', seq: 2, t: 1 },
        ],
      }),
    )
    expect(chat.title).toBe('Hop')
    expect(chat.events.map((event) => event.type)).toEqual(['session.started'])
  })

  it('says when a mission is gone', async () => {
    await expect(fetchChat('gone', answer(404, { error: 'No such mission' }))).rejects.toThrow('no longer exists')
  })
})
