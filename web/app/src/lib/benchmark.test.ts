import { describe, expect, it } from 'vitest'
import {
  STATUS_LABEL,
  categoryLabel,
  duration,
  episodeNote,
  failedCheck,
  percent,
  runDate,
  runSetup,
  score,
  sortCategories,
} from './benchmark.ts'

describe('benchmark labels', () => {
  it('scores and rounds, with a dash before anything has finished', () => {
    expect(score(340, 375)).toBe('340 / 375 · 91%')
    expect(percent(0, 0)).toBe('—')
  })

  it('says how long a run took', () => {
    expect(duration(40)).toBe('40 s')
    expect(duration(8 * 60 + 10)).toBe('8 min')
    expect(duration(72 * 60)).toBe('1 h 12 min')
    expect(duration(120 * 60)).toBe('2 h')
  })

  it('dates a run from its start, or its folder name', () => {
    const fromId = runDate({ id: '20261220_140301', started: null }, 'en-US')
    expect(fromId).toContain('Dec')
    expect(fromId).toContain('14:03')
    const fromNaN = runDate({ id: '20261220_140301', started: Number.NaN }, 'en-US')
    expect(fromNaN).toContain('Dec')
    expect(runDate({ id: 'odd', started: null })).toBe('odd')
  })

  it('names the setup, status, and ordered categories', () => {
    expect(runSetup({ suite: 'tt', mode: 'agentic', model: 'deepseek-flash' })).toBe('TT suite · Agentic · deepseek-v4.1-flash')
    expect(runSetup({ suite: 'tt', mode: 'agentic', model: 'deepseek-v4-pro', thinking: 'high' })).toBe(
      'TT suite · Agentic · deepseek-v4-pro · High thinking',
    )
    expect(runSetup({ suite: 'tt', mode: 'agentic', model: 'm', thinking: 'instant' })).toBe('TT suite · Agentic · m')
    expect(runSetup({ suite: 'full', mode: 'one_shot', model: null })).toBe('Full-length suite · One-shot')
    expect(categoryLabel('compound')).toBe('Compound')
    expect(STATUS_LABEL.error).toBe('Error')
    expect(
      sortCategories({
        complex: { total: 1 },
        simple: { total: 3 },
        compound: { total: 2 },
      }).map(([name]) => name),
    ).toEqual(['simple', 'compound', 'complex'])
  })

  it('strips routine completion boilerplate from episode summaries while keeping failures', () => {
    expect(episodeNote('The drone has landed.')).toBe('')
    expect(
      episodeNote(
        'The drone has landed. 2 horizontal moves could not be verified: the TT cannot measure horizontal distance.',
      ),
    ).toBe('')
    expect(episodeNote('The drone is hovering, ready for your next command.')).toBe('')
    expect(episodeNote('No run')).toBe('')
    expect(episodeNote('Plan rejected: altitude exceeds 3.0 m')).toBe('Plan rejected: altitude exceeds 3.0 m')
    expect(episodeNote('Asked for clarification with no operator present: Which direction?')).toBe(
      'Asked for clarification with no operator present: Which direction?',
    )
  })

  it('says why a check failed', () => {
    expect(failedCheck({ name: 'min_path_m', target: 1.5, observed: 0.8234 })).toBe(
      'Path length: needs at least 1.5 m, flew 0.82 m',
    )
    expect(failedCheck({ name: 'min_yaw_abs_deg', target: 90, observed: null })).toBe('Total turn: needs at least 90°, flew —')
    expect(failedCheck({ name: 'forbids_tk', target: false, observed: true })).toBe('The plan must not use tk')
    expect(failedCheck({ name: 'requires_hv', target: true, observed: false })).toBe('The plan must use hv')
  })
})
