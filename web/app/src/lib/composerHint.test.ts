import { describe, expect, it } from 'vitest'
import { composerPlaceholder } from './composerHint.ts'

describe('composerPlaceholder', () => {
  it('names the ways to stop while the run is going, without Esc on a touch screen', () => {
    for (const phase of ['planning', 'awaiting_approval', 'executing', 'verifying', 'diagnosing', 'correcting'] as const) {
      expect(composerPlaceholder(phase)).toMatch(/^Press Esc to stop/)
      expect(composerPlaceholder(phase, 'normal', true)).toBe('Type / to stop')
    }
  })

  it('invites the answer while the agent waits on a question', () => {
    expect(composerPlaceholder('awaiting_reply')).toBe('Or reply directly…')
  })

  it('asks for the next instruction when the run is done', () => {
    expect(composerPlaceholder('finished')).toMatch(/^Give a follow-up,/)
  })

  it('says how to fly again after a hover or an emergency stop, whatever the run was doing', () => {
    expect(composerPlaceholder('finished', 'holding')).toMatch(/^Type \/resume to fly again/)
    expect(composerPlaceholder('finished', 'killed')).toMatch(/^Restart the flight server/)
    expect(composerPlaceholder('finished', 'holding', true)).toBe('Type /resume')
    expect(composerPlaceholder('finished', 'killed', true)).toBe('Restart the server')
  })

  it('asks for /land again when a landing failed', () => {
    expect(composerPlaceholder('finished', 'holding', false, true)).toBe('Type /land to try again')
  })
})
