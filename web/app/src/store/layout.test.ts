import { beforeEach, describe, expect, it } from 'vitest'
import { loadFixture } from '@/sources/fixtures'
import { useLayoutStore, startAutoOpenLiveSession } from './layout.ts'
import { useMissionStore } from './mission.ts'
import { showPage } from './page.ts'

const events = loadFixture('partial-rotation.llm-replan')
const runStarted = events.findIndex((event) => event.type === 'run.started')
/** The plan is written and approved: the run is initialized and the drone is about to move. */
const initialized = events.findIndex((event) => event.type === 'plan.approved')

describe('layout store', () => {
  beforeEach(() => {
    useMissionStore.getState().replace([])
    useLayoutStore.setState({ leftOpen: true, rightOpen: false, autoOpenLivePanel: true })
    showPage({ kind: 'missions' })
  })

  it('toggles each side independently', () => {
    useLayoutStore.getState().toggleRight()
    expect(useLayoutStore.getState()).toMatchObject({ leftOpen: true, rightOpen: true })
    useLayoutStore.getState().toggleLeft()
    expect(useLayoutStore.getState()).toMatchObject({ leftOpen: false, rightOpen: true })
  })

  it('stays shut while the agent is still planning', () => {
    const stop = startAutoOpenLiveSession()
    useMissionStore.getState().replace(events.slice(0, runStarted + 1))
    expect(useMissionStore.getState().mission.runs['run_1'].phase).toBe('planning')
    expect(useLayoutStore.getState().rightOpen).toBe(false)
    stop()
  })

  it('opens once the run is initialized', () => {
    const stop = startAutoOpenLiveSession()
    useMissionStore.getState().replace(events.slice(0, runStarted + 1))
    useMissionStore.getState().push(events.slice(runStarted + 1, initialized + 1))
    expect(useLayoutStore.getState().rightOpen).toBe(true)
    stop()
  })

  it('opens at once when the app opens on a run that is already under way', () => {
    useMissionStore.getState().replace(events.slice(0, initialized + 1))
    const stop = startAutoOpenLiveSession()
    expect(useLayoutStore.getState().rightOpen).toBe(true)
    stop()
  })

  it('respects a manual close until the next run is initialized', () => {
    const stop = startAutoOpenLiveSession()
    useMissionStore.getState().replace(events.slice(0, initialized + 1))
    useLayoutStore.getState().setRightOpen(false)
    // More events for the same run do not reopen it.
    useMissionStore.getState().push(events.slice(initialized + 1, initialized + 40))
    expect(useLayoutStore.getState().rightOpen).toBe(false)
    stop()
  })

  it('leaves the panel shut when the setting is off', () => {
    useLayoutStore.getState().setAutoOpenLivePanel(false)
    const stop = startAutoOpenLiveSession()
    useMissionStore.getState().replace(events.slice(0, initialized + 1))
    expect(useLayoutStore.getState().rightOpen).toBe(false)
    stop()
    useLayoutStore.getState().setAutoOpenLivePanel(true)
  })

  it('does not reopen when the replay seeks back and the count falls', () => {
    const stop = startAutoOpenLiveSession()
    useMissionStore.getState().replace(events.slice(0, initialized + 1))
    useLayoutStore.getState().setRightOpen(false)
    useMissionStore.getState().replace(events.slice(0, runStarted + 1))
    expect(useLayoutStore.getState().rightOpen).toBe(false)
    stop()
  })

  it('never opens the live panel for benchmark episodes or while on the Benchmark page', () => {
    const stop = startAutoOpenLiveSession()
    const benchmarkEvents = events.slice(0, initialized + 1).map((event) =>
      event.type === 'session.started' ? { ...event, benchmark: true } : event,
    )
    useMissionStore.getState().replace(benchmarkEvents)
    expect(useLayoutStore.getState().rightOpen).toBe(false)

    showPage({ kind: 'benchmark', id: null })
    useMissionStore.getState().replace(events.slice(0, initialized + 1))
    expect(useLayoutStore.getState().rightOpen).toBe(false)
    stop()
  })
})
