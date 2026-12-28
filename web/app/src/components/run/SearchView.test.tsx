import React from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { UiEvent } from '@/events'
import { useMissionStore } from '@/store/mission'
import { FoundPhotos, SearchView } from './SearchView'
import { TaskRow } from './TaskRow'

const image = 'data:image/jpeg;base64,AAAA'
type Body = UiEvent extends infer E ? (E extends UiEvent ? Omit<E, 'seq' | 't'> : never) : never

const start: Body[] = [
  { type: 'session.started', schemaVersion: 1, mode: 'real', limits: { maxAltitudeCm: 250, minBatteryPct: 20 } },
  { type: 'run.started', runId: 'r1', instruction: 'Find my backpack', strategy: 'rule_based', retryCap: 0 },
  {
    type: 'plan.created',
    runId: 'r1',
    plan: {
      id: 'p1',
      version: 1,
      requiresApproval: false,
      tasks: [
        { id: 't1', action: { kind: 'find', things: ['backpack', 'bottle'] }, label: 'Find a backpack, or else a bottle', verifiable: true },
      ],
    },
  },
  { type: 'task.started', runId: 'r1', taskId: 't1', attempt: 0, expected: null },
]
const look = (more: object): Body => ({
  type: 'find.look', runId: 'r1', taskId: 't1', look: null, of: 8, headingDeg: 0, check: false, image, ...more,
})
const nothing = look({ look: 1 })
const bottle = look({ look: 2, headingDeg: 45, seen: 'bottle', confidence: 0.7, box: [0.1, 0.2, 0.3, 0.6] })
const backpack = look({
  headingDeg: 90, check: true, seen: 'backpack', seenAs: 'handbag', confidence: 0.774, box: [0.4, 0.5, 0.6, 0.9],
})
const done = (verdict: 'verified' | 'deviated'): Body => ({
  type: 'verify.result', runId: 'r1', taskId: 't1', verdict, expected: null, observed: null, residual: null,
})

const play = (...events: Body[]) =>
  useMissionStore.getState().replace([...start, ...events].map((event, i) => ({ ...event, seq: i + 1, t: i }) as UiEvent))
const html = (element: React.ReactElement) => renderToStaticMarkup(element)

describe('a search in the thread', () => {
  beforeEach(() => {
    vi.spyOn(React, 'useSyncExternalStore').mockImplementation((_, get) => get())
  })
  afterEach(() => vi.restoreAllMocks())

  it('shows nothing before its first picture', () => {
    play()
    expect(html(<SearchView runId="r1" taskId="t1" />)).toBe('')
  })

  it('shows the newest picture with its box, and a place for each direction', () => {
    play(nothing, bottle)
    const view = html(<SearchView runId="r1" taskId="t1" />)
    expect(view).toContain('bottle 70%')
    expect(view).toContain('a bottle · heading 45°')
    expect(view.match(/<li/g)).toHaveLength(8)
    expect(view.match(/<img/g)).toHaveLength(3) // the newest, and two in the strip
    expect(html(<TaskRow runId="r1" taskId="t1" />)).toContain('look 2 of 8')
  })

  it('keeps only the strip under the step once it ends, and puts what was found in the report', () => {
    play(nothing, bottle, backpack, done('verified'))
    expect(html(<SearchView runId="r1" taskId="t1" />)).not.toContain('<figure')
    expect(html(<TaskRow runId="r1" taskId="t1" />)).toContain('backpack 77%')
    const found = html(<FoundPhotos runId="r1" />)
    expect(found).toContain('backpack 77%')
    expect(found).toContain('It looks like a handbag to me')
  })

  const verdict = (fits: boolean | null, what: string, headingDeg = 60): Body => ({
    type: 'find.verdict', runId: 'r1', taskId: 't1', wanted: 'blue bottle', fits, what,
    by: fits === null ? '' : 'DeepSeek', latencyMs: 700, headingDeg,
  })
  const again = look({ headingDeg: 60, check: true, seen: 'bottle', confidence: 0.8, box: [0.4, 0.2, 0.5, 0.6] })

  it('tells what was passed by, and marks the direction it was seen in', () => {
    play(nothing, bottle, again, verdict(false, 'red bottle on a desk'))
    const now = html(<SearchView runId="r1" taskId="t1" />)
    expect(now).toContain('This is a red bottle on a desk, not the blue bottle.')
    expect(now).toContain('keep looking')
    expect(now.match(/red bottle on a desk/g)).toHaveLength(1) // under the picture, and not again in the list
    expect(now.match(/border-warn/g)).toHaveLength(2) // the box, and one place in the strip
    play(nothing, bottle, again, verdict(false, 'red bottle on a desk'), look({ look: 3, headingDeg: 90 }))
    const later = html(<SearchView runId="r1" taskId="t1" />)
    expect(later).toContain('aria-label="Passed by"')
    expect(later).not.toContain('keep looking') // said once, when it was passed by
    expect(later).not.toContain('border-ok')
    expect(html(<FoundPhotos runId="r1" />)).toBe('')
  })

  it('names what the LLM recognised in the report, or says that nobody checked', () => {
    play(nothing, bottle, again, verdict(true, 'blue bottle by a lamp'), done('verified'))
    expect(html(<TaskRow runId="r1" taskId="t1" />)).toContain('blue bottle 80%')
    expect(html(<FoundPhotos runId="r1" />)).toContain('I see a blue bottle by a lamp.')
    expect(html(<FoundPhotos runId="r1" />)).not.toContain('DeepSeek')
    play(nothing, bottle, again, verdict(null, ''), done('verified'))
    expect(html(<FoundPhotos runId="r1" />)).toContain('check that this is the blue bottle')
  })

  it('reports what only the LLM saw, without how sure the model was', () => {
    play(nothing, look({ headingDeg: 60, check: true }), verdict(true, ''), done('verified'))
    const row = html(<TaskRow runId="r1" taskId="t1" />)
    expect(row).toContain('blue bottle')
    expect(row).not.toContain('0%')
    expect(html(<FoundPhotos runId="r1" />)).toContain('I see the blue bottle.')
  })

  it('reports no photo for a search that found nothing, whatever it passed', () => {
    play(nothing, bottle, done('deviated'))
    expect(html(<FoundPhotos runId="r1" />)).toBe('')
  })

  const stop = (n: number, distanceCm?: number, more: object = {}): Body => ({
    type: 'find.look', runId: 'r1', taskId: 't2', look: n, of: 0, headingDeg: 60, check: false, image,
    ...(distanceCm ? { seen: 'bottle', confidence: 0.8, box: [0.4, 0.2, 0.5, 0.6], distanceCm } : {}), ...more,
  })
  const plan: Body = {
    type: 'plan.created', runId: 'r1',
    plan: {
      id: 'p2', version: 1, requiresApproval: false,
      tasks: [
        { id: 't1', action: { kind: 'find', things: ['bottle'] }, label: 'Find a bottle', verifiable: true },
        { id: 't2', action: { kind: 'near' }, label: 'Fly up to it', verifiable: true },
      ],
    },
  }
  const onWay: Body[] = [plan, { type: 'task.started', runId: 'r1', taskId: 't2', attempt: 0, expected: null }]
  const arrived: Body = { type: 'verify.result', runId: 'r1', taskId: 't2', verdict: 'verified', expected: null, observed: null, residual: null }

  it('shows each stop on the way to a thing with its distance', () => {
    play(...onWay, stop(1, 204), stop(2, 151))
    const view = html(<SearchView runId="r1" taskId="t2" />)
    expect(view).toContain('bottle 80% · 1.5 m')
    expect(view).toContain('a bottle, about 1.5 m away')
    expect(view.match(/<li/g)).toHaveLength(2)
    expect(view).toContain('2.0 m')
    expect(html(<TaskRow runId="r1" taskId="t2" />)).toContain('1.5 m away')
  })

  it('says when the thing went out of sight', () => {
    play(...onWay, stop(1, 204), stop(2))
    const view = html(<SearchView runId="r1" taskId="t2" />)
    expect(view).toContain('Out of sight')
    expect(view.match(/border-warn/g)).toHaveLength(1)
  })

  it('reports the picture from near by in place of the one it was found on', () => {
    play(...onWay, { ...again, seen: 'bottle', confidence: 0.61 } as Body, done('verified'), stop(1, 204), stop(2, 108), arrived)
    const found = html(<FoundPhotos runId="r1" />)
    expect(found.match(/<figure/g)).toHaveLength(1)
    expect(found).toContain('bottle 80% · 1.1 m')
  })
})
