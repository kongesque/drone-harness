import React from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { UiEvent } from '@/events'
import { useLiveStore } from '@/store/live'
import { useMissionStore } from '@/store/mission'
import { Simulator } from './Simulator'

const session = (benchmark?: boolean): UiEvent => ({
  type: 'session.started',
  seq: 1,
  t: 0,
  schemaVersion: 1,
  mode: 'sim',
  limits: { maxAltitudeCm: 300, minBatteryPct: 20 },
  benchmark,
})
const flight: UiEvent = {
  type: 'run.started',
  seq: 2,
  t: 10,
  runId: 'r1',
  instruction: 'Take off and land.',
  strategy: 'llm_replan',
  retryCap: 1,
}

const card = (live: boolean, words?: string) => renderToStaticMarkup(<Simulator live={live} words={words} />)
const SCENE = '<section aria-label="Drone in 3D"'

describe("the Evaluation page's simulator", () => {
  beforeEach(() => {
    // Rendered to HTML, a store gives its first state; these tests set another.
    vi.spyOn(React, 'useSyncExternalStore').mockImplementation((_, get) => get())
    useLiveStore.setState({ available: true, active: true })
  })
  afterEach(() => {
    vi.restoreAllMocks()
    useLiveStore.setState({ available: null, active: false })
    useMissionStore.getState().replace([])
  })

  it('shows the drone with no run going, and while one goes', () => {
    useMissionStore.getState().replace([session()])
    expect(card(false)).toContain(SCENE)
    useMissionStore.getState().replace([session(true), flight])
    expect(card(true)).toContain(SCENE)
  })

  it('says that the model is loading, until a flight starts', () => {
    useMissionStore.getState().replace([session()])
    expect(card(true, 'Loading the model…')).toContain('Loading the model…')
    useMissionStore.getState().replace([session(true), flight])
    expect(card(true, 'Loading the model…')).not.toContain('Loading the model…')
  })

  it('says why there is no scene instead of showing an empty box', () => {
    expect(card(false)).toContain('Opening the simulator…')
    useLiveStore.setState({ available: false, active: false })
    expect(card(false)).toContain('The flight server does not answer.')
    expect(card(false)).not.toContain(SCENE)
  })
})
