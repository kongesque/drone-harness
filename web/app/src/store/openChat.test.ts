import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { loadFixture } from '@/sources/fixtures'
import { useChatsStore } from './chats.ts'
import { useLayoutStore } from './layout.ts'
import { newMission, openChat, useLiveStore } from './live.ts'
import { useMissionStore } from './mission.ts'

const events = loadFixture('partial-rotation.llm-replan')
const lastSeq = events.at(-1)!.seq

/** The stream the page has open, to send it events by hand. */
let stream: { onmessage: ((event: { data: string }) => void) | null; close: () => void }
let chat: Promise<unknown>
const runs = () => useMissionStore.getState().mission.runOrder.length
const chats = () => useChatsStore.getState()
const send = (from: number, to?: number) => {
  for (const event of events.slice(from, to)) stream.onmessage?.({ data: JSON.stringify(event) })
}

beforeEach(() => {
  vi.useFakeTimers()
  vi.stubGlobal('EventSource', function () {
    stream = { onmessage: null, close: () => {} }
    return stream
  })
  vi.stubGlobal('fetch', async (url: string) => {
    const body = url.includes('/events') ? { lastSeq } : url.includes('/chats/') ? await chat : {}
    return { ok: true, json: () => Promise.resolve(body) }
  })
  chat = Promise.resolve({ id: 'old', title: 'Old', events })
  useLiveStore.setState({ available: true, active: false, since: 0 })
  useChatsStore.setState({ opening: null, openingLate: false, current: 'now' })
  useLayoutStore.setState({ rightOpen: false, panelOff: false })
  useMissionStore.getState().replace(events)
})
afterEach(() => {
  useLiveStore.getState().disconnect()
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

describe('openChat', () => {
  it('leaves the page before on screen until the whole backlog is there', async () => {
    const before = useMissionStore.getState().mission
    await openChat('now')
    send(0, 5)
    await vi.advanceTimersByTimeAsync(100)
    expect(useMissionStore.getState().mission).toBe(before)
    expect(chats()).toMatchObject({ opening: 'now', openingLate: false })
    const { shown, opened } = chats()
    send(5)
    await vi.advanceTimersByTimeAsync(100)
    expect(useMissionStore.getState().mission).not.toBe(before)
    expect(runs()).toBeGreaterThan(0)
    expect(chats()).toMatchObject({ opening: null, shown: shown + 1, opened: opened + 1 })
    expect(useLayoutStore.getState().rightOpen).toBe(true)
  })

  it('puts the switch on the side the live mission flies, so that Settings does not switch it away', async () => {
    useLayoutStore.getState().setFlightMode('real')
    await openChat('now')
    send(0)
    await vi.advanceTimersByTimeAsync(100)
    expect(useMissionStore.getState().mission.session?.mode).toBe('sim')
    expect(useLayoutStore.getState().flightMode).toBe('sim')
    // New mission goes back to what was chosen.
    newMission()
    expect(useLayoutStore.getState().flightMode).toBe('real')
  })

  it('leaves the switch alone for an earlier mission', async () => {
    useLayoutStore.getState().setFlightMode('real')
    await openChat('old')
    expect(useMissionStore.getState().mission.session?.mode).toBe('sim')
    expect(useLayoutStore.getState().flightMode).toBe('real')
  })

  it('does not hold a backlog back for long, and says that it is loading', async () => {
    await openChat('now')
    send(0, 5)
    await vi.advanceTimersByTimeAsync(500)
    expect(chats().openingLate).toBe(true)
    await vi.advanceTimersByTimeAsync(1100)
    expect(useMissionStore.getState().mission.lastSeq).toBe(events[4].seq)
  })

  it('keeps the message box when the mission is already on screen', async () => {
    const { opened } = chats()
    await openChat('now', { sameView: true })
    send(0)
    await vi.advanceTimersByTimeAsync(100)
    expect(chats()).toMatchObject({ opening: null, opened })
  })

  it('leaves the live panel closed when it was closed by hand', async () => {
    useLayoutStore.setState({ panelOff: true })
    expect(await openChat('old')).toBeNull()
    expect(runs()).toBeGreaterThan(0)
    expect(useLayoutStore.getState().rightOpen).toBe(false)
  })

  it('does not take the page back from New mission', async () => {
    let arrive = (_: unknown) => {}
    chat = new Promise((resolve) => (arrive = resolve))
    const { shown } = chats()
    const opening = openChat('old')
    newMission()
    arrive({ id: 'old', title: 'Old', events })
    await opening
    expect(chats()).toMatchObject({ opening: null, shown })
    expect(useLiveStore.getState().active).toBe(true)
  })
})
