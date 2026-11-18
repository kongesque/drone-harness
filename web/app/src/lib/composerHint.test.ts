import { describe, expect, it } from 'vitest'
import { composerPlaceholder } from './composerHint.ts'

describe('composerPlaceholder', () => {
  it('is generic before there is a run', () => {
    expect(composerPlaceholder(undefined)).toMatch(/^Message the run/)
  })

  it('invites steering while the run is going', () => {
    for (const phase of ['planning', 'awaiting_approval', 'executing', 'verifying', 'diagnosing', 'correcting'] as const) {
      expect(composerPlaceholder(phase)).toMatch(/^Steer the run/)
    }
  })

  it('invites the answer while the agent waits on a question', () => {
    expect(composerPlaceholder('awaiting_reply')).toBe('Or reply directly…')
  })

  it('asks for the next instruction when the run is done', () => {
    expect(composerPlaceholder('finished')).toMatch(/^Give a follow-up instruction/)
  })
})
