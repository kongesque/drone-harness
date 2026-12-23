import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { loadFixture } from '@/sources/fixtures'
import { startChatSync, useChatsStore } from './chats.ts'
import { startFollowingServerSession } from './droneSwitch.ts'
import { useLayoutStore } from './layout.ts'
import { useLiveStore } from './live.ts'
import { useMissionStore } from './mission.ts'

const events = loadFixture('partial-rotation.llm-replan')
const runStarted = events.findIndex((event) => event.type === 'run.started')
const runFinished = events.findIndex((event) => event.type === 'run.finished')

describe('saved missions follow the live stream', () => {
  const refresh = useChatsStore.getState().refresh
  let refreshes = 0
  let stop = () => {}

  beforeEach(() => {
    vi.useFakeTimers()
    refreshes = 0
    useChatsStore.setState({
      refresh: async () => {
        refreshes++
      },
    })
    useMissionStore.getState().replace([])
    useLiveStore.setState({ active: true, since: 0 })
    const stopChats = startChatSync(() => useLiveStore.getState().active)
    const stopSession = startFollowingServerSession()
    stop = () => {
      stopChats()
      stopSession()
    }
  })

  afterEach(() => {
    stop()
    vi.useRealTimers()
    useChatsStore.setState({ refresh })
    useLiveStore.setState({ active: false, since: 0 })
    useLayoutStore.getState().setFlightMode('sim')
  })

  it('refreshes them when a run starts and when it finishes', () => {
    useMissionStore.getState().push(events.slice(0, runStarted + 1))
    vi.advanceTimersByTime(500)
    expect(refreshes).toBe(1)

    useMissionStore.getState().push(events.slice(runStarted + 1, runFinished))
    vi.advanceTimersByTime(500)
    expect(refreshes).toBe(1)

    useMissionStore.getState().push(events.slice(runFinished, runFinished + 1))
    vi.advanceTimersByTime(500)
    expect(refreshes).toBe(2)
  })

  it('refreshes them at once when the server starts a new session, and shows what it flies', () => {
    const session = events[0]
    if (session.type !== 'session.started') throw new Error('The recording does not start with its session.')
    useMissionStore.getState().push([session])
    expect(refreshes).toBe(0)

    useLiveStore.setState({ since: 3 })
    useMissionStore.getState().push([{ ...session, mode: 'real' }])
    expect(refreshes).toBe(1)
    expect(useLiveStore.getState().since).toBe(0)
    expect(useLayoutStore.getState().flightMode).toBe('real')
  })
})
