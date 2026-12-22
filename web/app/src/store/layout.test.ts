import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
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
    useLayoutStore.setState({ leftOpen: true, rightOpen: false })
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

  it('does not reopen when the replay seeks back and the count falls', () => {
    const stop = startAutoOpenLiveSession()
    useMissionStore.getState().replace(events.slice(0, initialized + 1))
    useLayoutStore.getState().setRightOpen(false)
    useMissionStore.getState().replace(events.slice(0, runStarted + 1))
    expect(useLayoutStore.getState().rightOpen).toBe(false)
    stop()
  })

  it('never opens the live panel for evaluation episodes or while on the Evaluation page', () => {
    const stop = startAutoOpenLiveSession()
    const benchmarkEvents = events.slice(0, initialized + 1).map((event) =>
      event.type === 'session.started' ? { ...event, benchmark: true } : event,
    )
    useMissionStore.getState().replace(benchmarkEvents)
    expect(useLayoutStore.getState().rightOpen).toBe(false)

    showPage({ kind: 'evaluation', tab: 'models', id: null })
    useMissionStore.getState().replace(events.slice(0, initialized + 1))
    expect(useLayoutStore.getState().rightOpen).toBe(false)
    stop()
  })
})

describe('the "Show live camera" setting', () => {
  const KEY = 'uav-ui.layout.v1'
  afterEach(() => {
    vi.unstubAllGlobals()
    vi.resetModules()
  })

  /** A tab that opens with `saved` in the browser's storage. */
  async function openTab(saved?: object) {
    const items = new Map(saved ? [[KEY, JSON.stringify(saved)]] : [])
    vi.stubGlobal('localStorage', {
      getItem: (key: string) => items.get(key) ?? null,
      setItem: (key: string, value: string) => void items.set(key, value),
    })
    const page = new EventTarget()
    vi.stubGlobal('window', page)
    vi.resetModules()
    const layout = await import('./layout.ts')
    return {
      ...layout,
      shown: () => layout.useLayoutStore.getState().showLiveCamera,
      stored: () => JSON.parse(items.get(KEY) ?? 'null') as unknown,
      /** Another tab saves `next`; null clears the storage. */
      saveElsewhere: (next: object | null) => {
        if (next) items.set(KEY, JSON.stringify(next))
        else items.clear()
        page.dispatchEvent(Object.assign(new Event('storage'), { key: next ? KEY : null }))
      },
    }
  }

  it('is off by default, and the setting it replaced does not count', async () => {
    expect((await openTab()).shown()).toBe(false)
    const tab = await openTab({ leftOpen: false, autoOpenLivePanel: true })
    expect(tab.shown()).toBe(false)
    expect(tab.useLayoutStore.getState().leftOpen).toBe(false)
    // Off, the old one kept the live panel shut. It opens by itself now.
    expect((await openTab({ autoOpenLivePanel: false })).panelOpensItself()).toBe(true)
  })

  it('is saved, and the sidebar is saved beside it', async () => {
    const tab = await openTab()
    tab.useLayoutStore.getState().setShowLiveCamera(true)
    expect(tab.shown()).toBe(true)
    expect(tab.stored()).toEqual({ leftOpen: true, showLiveCamera: true })
    tab.useLayoutStore.getState().toggleLeft()
    expect(tab.stored()).toEqual({ leftOpen: false, showLiveCamera: true })
    expect((await openTab({ leftOpen: true, showLiveCamera: true })).shown()).toBe(true)
  })

  it('follows a change made in another tab, and leaves the sidebar as it is here', async () => {
    const tab = await openTab({ leftOpen: true, showLiveCamera: true })
    const stop = tab.startCameraSettingSync()
    tab.saveElsewhere({ leftOpen: false, showLiveCamera: false })
    expect(tab.useLayoutStore.getState()).toMatchObject({ leftOpen: true, showLiveCamera: false })
    tab.saveElsewhere({ leftOpen: false, showLiveCamera: true })
    expect(tab.shown()).toBe(true)
    tab.saveElsewhere(null)
    expect(tab.shown()).toBe(false)
    stop()
    tab.saveElsewhere({ leftOpen: true, showLiveCamera: true })
    expect(tab.shown()).toBe(false)
  })
})
