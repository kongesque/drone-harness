import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { startChatSync, useChatsStore } from './chats.ts'
import { startFollowingServerSession } from './droneSwitch.ts'
import { useLiveStore } from './live.ts'
import { useMissionStore } from './mission.ts'
import { goToEvaluation } from './navigation.ts'
import { showPage, usePageStore } from './page.ts'

describe('evaluation session and navigation state', () => {
  beforeEach(() => {
    vi.useFakeTimers()
    useMissionStore.getState().replace([])
    useLiveStore.setState({ active: true, since: 0 })
    showPage({ kind: 'missions' })
  })

  afterEach(() => {
    vi.useRealTimers()
    vi.restoreAllMocks()
    useLiveStore.setState({ active: false, since: 0 })
  })

  it('skips saved-chat refreshes across evaluation episodes and refreshes on an interactive session', () => {
    let refreshes = 0
    vi.spyOn(useChatsStore.getState(), 'refresh').mockImplementation(async () => {
      refreshes++
    })
    const stopChats = startChatSync(() => true)
    const stopSession = startFollowingServerSession()

    useMissionStore.getState().push([
      {
        type: 'session.started',
        seq: 1,
        t: 0,
        schemaVersion: 1,
        mode: 'sim',
        limits: { maxAltitudeCm: 300, minBatteryPct: 20 },
        benchmark: true,
      },
      {
        type: 'run.started',
        seq: 2,
        t: 10,
        runId: 'r1',
        instruction: 'Take off and land.',
        strategy: 'rule_based',
        retryCap: 1,
      },
    ])
    vi.advanceTimersByTime(500)
    expect(refreshes).toBe(0)

    // Next episode replaces the session with another evaluation session: still no chat refresh.
    useMissionStore.getState().push([
      {
        type: 'session.started',
        seq: 1,
        t: 0,
        schemaVersion: 1,
        mode: 'sim',
        limits: { maxAltitudeCm: 300, minBatteryPct: 20 },
        benchmark: true,
      },
    ])
    vi.advanceTimersByTime(500)
    expect(refreshes).toBe(0)

    // Baseline finishes and the server restores an interactive session: refreshes chats.
    useMissionStore.getState().push([
      {
        type: 'session.started',
        seq: 1,
        t: 0,
        schemaVersion: 1,
        mode: 'sim',
        limits: { maxAltitudeCm: 300, minBatteryPct: 20 },
      },
    ])
    expect(refreshes).toBe(1)

    stopChats()
    stopSession()
  })

  it('replaces history when returning to the model comparison after deleting a run', () => {
    const pushed: string[] = []
    const replaced: string[] = []
    const location = { pathname: '/evaluation' }
    vi.stubGlobal('window', {
      location,
      history: {
        pushState: (_state: unknown, _title: string, url: string) => {
          pushed.push(url)
          location.pathname = url
        },
        replaceState: (_state: unknown, _title: string, url: string) => {
          replaced.push(url)
          location.pathname = url
        },
      },
    })

    goToEvaluation({ id: '20261220_140301' })
    expect(pushed).toEqual(['/evaluation/20261220_140301'])
    expect(usePageStore.getState().page).toEqual({ kind: 'evaluation', tab: 'models', id: '20261220_140301' })

    goToEvaluation({ replace: true })
    expect(replaced).toEqual(['/evaluation'])
    expect(pushed).toEqual(['/evaluation/20261220_140301'])
    expect(usePageStore.getState().page).toEqual({ kind: 'evaluation', tab: 'models', id: null })
  })
})
