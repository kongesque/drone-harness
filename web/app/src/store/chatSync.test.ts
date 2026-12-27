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
    useLiveStore.setState({ active: true, status: 'open', since: 0 })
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
    useLiveStore.setState({ active: false, status: 'closed', since: 0 })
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

    // Another tab chose Simulator.
    useMissionStore.getState().push([{ ...session, mode: 'sim' }])
    expect(useLayoutStore.getState().flightMode).toBe('sim')
  })

  it('stays on the side chosen when the page opens or the server restarts in the simulator', () => {
    const session = events[0]
    if (session.type !== 'session.started') throw new Error('The recording does not start with its session.')
    const { getState } = useLayoutStore
    getState().setFlightMode('real')
    useMissionStore.getState().push([session])
    expect(getState().flightMode).toBe('real')

    useLiveStore.setState({ status: 'reconnecting' })
    useLiveStore.setState({ status: 'open' })
    useMissionStore.getState().push([{ ...session }])
    expect(getState().flightMode).toBe('real')

    // Only a server that is on the real drone decides.
    getState().setFlightMode('sim')
    useLiveStore.setState({ status: 'reconnecting' })
    useLiveStore.setState({ status: 'open' })
    useMissionStore.getState().push([{ ...session, mode: 'real' }])
    expect(getState().flightMode).toBe('real')
  })

  it('follows another tab after the stream only dropped for a moment', () => {
    const session = events[0]
    if (session.type !== 'session.started') throw new Error('The recording does not start with its session.')
    useMissionStore.getState().push([{ ...session, mode: 'real' }])
    useLiveStore.setState({ status: 'reconnecting' })
    useLiveStore.setState({ status: 'open' })
    useMissionStore.getState().push(events.slice(1, 3))
    useMissionStore.getState().push([{ ...session, mode: 'sim' }])
    expect(useLayoutStore.getState().flightMode).toBe('sim')
  })
})
