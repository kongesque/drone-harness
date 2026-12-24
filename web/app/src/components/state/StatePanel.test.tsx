import React from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { reduceAll, type UiEvent } from '@/events'
import { loadFixture } from '@/sources/fixtures'
import { useLayoutStore } from '@/store/layout'
import { useMissionStore } from '@/store/mission'
import { StatePanel } from './StatePanel'

const fixture = loadFixture('partial-rotation.llm-replan')
const limits = reduceAll(fixture).session?.limits

/** The panel over a flight of one mode, as HTML. Only the camera box asks the server for frames. */
function panel(mode: 'real' | 'sim', { liveDrone = mode === 'real', missionPads = false } = {}) {
  const events = fixture.map((event): UiEvent =>
    event.type === 'session.started' ? { ...event, mode, limits: { ...event.limits, missionPads } } : event,
  )
  useMissionStore.getState().replace(events)
  return renderToStaticMarkup(<StatePanel liveDrone={liveDrone} />)
}

describe('the live panel', () => {
  beforeEach(() => {
    // Rendered to HTML, a store gives its first state; these tests set another.
    vi.spyOn(React, 'useSyncExternalStore').mockImplementation((_, get) => get())
  })
  afterEach(() => {
    vi.restoreAllMocks()
    useLayoutStore.setState({ showLiveCamera: false })
  })

  it('has no camera box for a real flight while the camera is off, and starts with the readings', () => {
    expect(limits).toBeDefined()
    for (const html of [panel('real'), panel('real', { liveDrone: false })]) {
      expect(html).not.toContain('<section aria-label="Live drone camera"')
      expect(html).not.toContain('Drone camera')
      expect(html).toMatch(/^<div [^>]*><dl>/)
    }
  })

  it('shows the camera while it is on', () => {
    useLayoutStore.setState({ showLiveCamera: true })
    expect(panel('real')).toContain('aria-label="Live drone camera"')
    expect(panel('real', { liveDrone: false })).toContain('Disconnected')
  })

  it('keeps the 3D view of a simulated flight either way', () => {
    for (const showLiveCamera of [false, true]) {
      useLayoutStore.setState({ showLiveCamera })
      expect(panel('sim')).toContain('aria-label="Drone in 3D"')
    }
  })

  it('has a mission pad row only while pads are on', () => {
    expect(panel('real', { missionPads: true })).toContain('Mission pad')
    expect(panel('real')).not.toContain('Mission pad')
  })
})
