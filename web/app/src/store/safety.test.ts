import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { setCommandChannel } from '@/commands/channel'
import type { ClientMessage } from '@/events'
import { loadFixture } from '@/sources/fixtures'
import { useMissionStore } from './mission.ts'
import { NO_RESPONSE_MS, startSafetyWatcher, useSafetyStore } from './safety.ts'

const events = loadFixture('partial-rotation.llm-replan')

describe('safety store', () => {
  let sent: ClientMessage[]
  let unregister: () => void
  let stopWatching: () => void

  beforeEach(() => {
    vi.useFakeTimers()
    sent = []
    unregister = setCommandChannel({
      send: (message) => {
        sent.push(message)
      },
    })
    stopWatching = startSafetyWatcher()
    useSafetyStore.getState().clear()
    useMissionStore.getState().replace(events.slice(0, 5))
  })

  afterEach(() => {
    stopWatching()
    unregister()
    useSafetyStore.getState().clear()
    vi.useRealTimers()
  })

  it('sends a stop request and marks it pending', () => {
    useSafetyStore.getState().request('hold')
    expect(sent).toEqual([{ type: 'safety.stop', action: 'hold' }])
    expect(useSafetyStore.getState()).toMatchObject({ pending: 'hold', noResponse: false })
  })

  it('flags a missing answer once the wait is over', () => {
    useSafetyStore.getState().request('land')
    vi.advanceTimersByTime(NO_RESPONSE_MS - 1)
    expect(useSafetyStore.getState().noResponse).toBe(false)
    vi.advanceTimersByTime(1)
    expect(useSafetyStore.getState().noResponse).toBe(true)
  })

  it('clears the request when the backend reports a safety state', () => {
    useSafetyStore.getState().request('hold')
    vi.advanceTimersByTime(NO_RESPONSE_MS)
    expect(useSafetyStore.getState().noResponse).toBe(true)

    const { mission } = useMissionStore.getState()
    useMissionStore.getState().push([
      { seq: mission.lastSeq + 1, t: mission.now, type: 'safety.state', state: 'holding', source: 'ui' },
    ])
    expect(useSafetyStore.getState()).toMatchObject({ pending: null, noResponse: false })
  })

  it('also clears when the hardware button changes the state with no UI request', () => {
    const { mission } = useMissionStore.getState()
    useMissionStore.getState().push([
      { seq: mission.lastSeq + 1, t: mission.now, type: 'safety.state', state: 'landing', source: 'hardware' },
    ])
    expect(useSafetyStore.getState().pending).toBeNull()
    expect(useMissionStore.getState().mission.safety).toMatchObject({ state: 'landing', source: 'hardware' })
  })

  it('restarts the wait when a second request replaces the first', () => {
    useSafetyStore.getState().request('hold')
    vi.advanceTimersByTime(1500)
    useSafetyStore.getState().request('kill')
    vi.advanceTimersByTime(1500)
    // 3 s since the first request, but only 1.5 s since the one that counts.
    expect(useSafetyStore.getState()).toMatchObject({ pending: 'kill', noResponse: false })
    vi.advanceTimersByTime(500)
    expect(useSafetyStore.getState().noResponse).toBe(true)
  })

  it('says why a release was declined', async () => {
    setCommandChannel({ send: () => ({ accepted: false, reason: 'The drone is not holding' }) })
    useSafetyStore.getState().release()
    await vi.waitFor(() => expect(useSafetyStore.getState().error).toBe('The drone is not holding'))
  })

  it('release sends the request and clears any wait', () => {
    useSafetyStore.getState().request('hold')
    useSafetyStore.getState().release()
    expect(sent.at(-1)).toEqual({ type: 'safety.release' })
    expect(useSafetyStore.getState()).toMatchObject({ pending: null, noResponse: false })
    vi.advanceTimersByTime(NO_RESPONSE_MS * 2)
    expect(useSafetyStore.getState().noResponse).toBe(false)
  })
})
