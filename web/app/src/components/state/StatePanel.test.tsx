import React from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { reduceAll, selectRuns, type UiEvent } from '@/events'
import { loadFixture } from '@/sources/fixtures'
import { useLayoutStore } from '@/store/layout'
import { useLiveStore } from '@/store/live'
import { useMissionStore } from '@/store/mission'
import { StatePanel } from './StatePanel'

const fixture = loadFixture('partial-rotation.llm-replan')
const limits = reduceAll(fixture).session?.limits

/** The panel over a flight of one mode, as HTML. Only the camera box asks the server for frames. */
function panel(
  mode: 'real' | 'sim',
  { liveDrone = mode === 'real', missionPads = false, room, runRoom = room }: { liveDrone?: boolean; missionPads?: boolean; room?: string; runRoom?: string } = {},
) {
  const events = fixture.map((event): UiEvent =>
    event.type === 'session.started'
      ? { ...event, mode, room, limits: { ...event.limits, missionPads } }
      : event.type === 'run.started'
        ? { ...event, room: runRoom }
        : event,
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

  describe('the room', () => {
    afterEach(() => useLiveStore.setState({ active: false }))

    it('shows the camera beside the 3D view only for a flight in a room, while the simulator is there', () => {
      useLiveStore.setState({ active: true })
      const html = panel('sim', { room: 'living-room' })
      expect(html).toContain('aria-label="Drone in 3D"')
      expect(html).toContain('camera large')
      expect(panel('sim')).not.toContain('camera large')
      useLiveStore.setState({ active: false })
      expect(panel('sim', { room: 'living-room' })).not.toContain('camera large')
    })

    it('draws a run recorded without a room on the grid, also in a session that has one', () => {
      useLiveStore.setState({ active: true })
      expect(panel('sim', { room: 'living-room', runRoom: '' })).not.toContain('Make the view larger')
    })
  })

  it('has a mission pad row only while pads are on', () => {
    expect(panel('real', { missionPads: true })).toContain('Mission pad')
    expect(panel('real')).not.toContain('Mission pad')
  })

  describe('the battery', () => {
    const recorded = selectRuns(reduceAll(fixture)).at(-1)?.telemetry.at(-1)?.batteryPct
    const minimum = limits?.minBatteryPct ?? 0
    afterEach(() => useLiveStore.setState({ active: false, status: 'closed' }))

    /** The battery row's text once the server has reported these batteries, after the recorded run. */
    function battery(...reported: (number | null)[]) {
      panel('real')
      const { lastSeq } = useMissionStore.getState().mission
      useMissionStore.getState().push(
        reported.map((batteryPct, i): UiEvent => ({ type: 'drone.battery', seq: lastSeq + 1 + i, t: 90_000, batteryPct })),
      )
      const html = renderToStaticMarkup(<StatePanel liveDrone />)
      const row = html.slice(html.indexOf('>Battery<') + 1)
      return row.slice(0, row.indexOf('</dd>')).replace(/<[^>]*>/g, ' ').replace(/\s+/g, ' ')
    }

    it("is the run's own in a recording", () => {
      expect(recorded).toBeGreaterThan(0)
      expect(battery()).toContain(`${recorded}%`)
    })

    it('is live after a run, and unknown once the drone is offline', () => {
      expect(battery(65)).toContain('65%')
      const offline = battery(65, null)
      expect(offline).toContain('—')
      expect(offline).not.toContain('%')
    })

    it('is unknown while the flight server is out of reach', () => {
      useLiveStore.setState({ active: true, status: 'open' })
      expect(battery(65)).toContain('65%')
      useLiveStore.setState({ status: 'reconnecting' })
      expect(battery(65)).not.toContain('%')
    })

    it('is critical only below the takeoff minimum', () => {
      expect(battery(minimum - 1)).toContain('critical')
      expect(battery(minimum)).toContain('low')
      expect(battery(minimum)).not.toContain('critical')
    })
  })
})
