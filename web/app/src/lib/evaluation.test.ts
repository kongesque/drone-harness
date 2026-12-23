import { describe, expect, it } from 'vitest'
import {
  STATUS_LABEL,
  categoryLabel,
  comparedModels,
  countsAsScore,
  episodeNote,
  failedCheck,
  interval,
  percent,
  runDate,
  runError,
  runTitle,
  sortCategories,
  unfinished,
} from './evaluation.ts'

describe('evaluation labels', () => {
  it('scores and rounds, with a dash before anything has finished', () => {
    expect(percent(340, 375)).toBe('91%')
    expect(percent(0, 0)).toBe('–')
    expect(interval([0.8712, 0.9349])).toBe('87–93%')
  })

  it('gives a percentage only to a finished run of the whole suite', () => {
    expect(countsAsScore({ status: 'completed', completed: 3 })).toBe(false)
    expect(countsAsScore({ status: 'cancelled', completed: 300 })).toBe(false)
    expect(countsAsScore({ status: 'completed', completed: 375 })).toBe(true)
  })

  it('compares every model once, with those only installed at the end', () => {
    const row = { id: 'ollama/a', local: true, quickCheck: true, plain: null, context: null, harness: null }
    const listed = [
      { id: 'ollama/a', local: true, available: true, reason: null },
      { id: 'ollama/b', local: true, available: true, reason: null },
    ]
    expect(comparedModels([row], listed)).toEqual([row, { ...row, id: 'ollama/b', quickCheck: false }])
  })

  it('says why a run ended without the name of the error', () => {
    expect(runError('OllamaError: Ollama answered 500: not enough memory')).toBe('Ollama answered 500: not enough memory')
    expect(runError('The server stopped.')).toBe('The server stopped.')
  })

  it('dates a run from its start, or its folder name', () => {
    const fromId = runDate({ id: '20261220_140301', started: null }, 'en-US')
    expect(fromId).toContain('Dec')
    expect(fromId).toContain('14:03')
    const fromNaN = runDate({ id: '20261220_140301', started: Number.NaN }, 'en-US')
    expect(fromNaN).toContain('Dec')
    expect(runDate({ id: 'odd', started: null })).toBe('odd')
  })

  it('names a run, its status, and ordered categories', () => {
    expect(runTitle({ suite: 'tt', mode: 'agentic', model: 'deepseek-flash', thinking: 'instant' })).toBe('deepseek-v4.1-flash')
    expect(runTitle({ suite: 'tt', mode: 'plain', model: 'ollama/m:1b' })).toBe('m:1b, plain LLM')
    expect(runTitle({ suite: 'tt', mode: 'context', model: 'ollama/m:1b' })).toBe('m:1b, LLM + context')
    expect(runTitle({ suite: 'tt', mode: 'one_shot', model: 'ollama/m:1b' })).toBe('m:1b, one-shot')
    expect(runTitle({ suite: 'full', mode: 'agentic', model: null, thinking: 'high' })).toBe('Unknown model, high thinking, full lengths')
    expect(unfinished({ status: 'cancelled', completed: 2, total: 3 })).toBe('Stopped, 2 of 3 flown')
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
    expect(failedCheck({ name: 'min_yaw_abs_deg', target: 90, observed: null })).toBe('Total turn: needs at least 90°, flew –')
    expect(failedCheck({ name: 'forbids_tk', target: false, observed: true })).toBe('The plan must not use tk')
    expect(failedCheck({ name: 'requires_hv', target: true, observed: false })).toBe('The plan must use hv')
  })
})
