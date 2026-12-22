import { describe, expect, it } from 'vitest'
import { evaluationPath, chatPath, parseRoute } from './routes.ts'

describe('routes', () => {
  it('reads a chat id from /c/<id>, with or without a trailing slash', () => {
    expect(parseRoute('/c/778e73f32dc3')).toEqual({ kind: 'chat', id: '778e73f32dc3' })
    expect(parseRoute('/c/778e73f32dc3/')).toEqual({ kind: 'chat', id: '778e73f32dc3' })
  })

  it('treats everything else as home', () => {
    for (const path of ['/', '', '/c', '/c/', '/c/a/b', '/other', '/c/%E0%A4%A', '/benchmarks', '/benchmark/a/b', '/evaluations', '/evaluation/a/b']) {
      expect(parseRoute(path)).toEqual({ kind: 'home' })
    }
  })

  it('round-trips ids, escaping what needs it', () => {
    expect(chatPath('abc123')).toBe('/c/abc123')
    expect(parseRoute(chatPath('a b/c'))).toEqual({ kind: 'chat', id: 'a b/c' })
  })

  it('reads the evaluation tabs and one run', () => {
    const models = { kind: 'evaluation', tab: 'models', id: null }
    const feedback = { kind: 'evaluation', tab: 'feedback', id: null }
    const run = { kind: 'evaluation', tab: 'models', id: '20261220_140301' }
    expect(parseRoute('/evaluation')).toEqual(models)
    expect(parseRoute('/evaluation/')).toEqual(models)
    expect(parseRoute('/evaluation/feedback')).toEqual(feedback)
    expect(parseRoute('/evaluation/20261220_140301')).toEqual(run)
    expect(evaluationPath({ tab: 'models', id: null })).toBe('/evaluation')
    expect(evaluationPath({ tab: 'feedback', id: null })).toBe('/evaluation/feedback')
    expect(evaluationPath({ tab: 'models', id: '20261220_140301' })).toBe('/evaluation/20261220_140301')
  })

  it('still opens links from when the page was called Benchmark', () => {
    expect(parseRoute('/benchmark')).toEqual({ kind: 'evaluation', tab: 'models', id: null })
    expect(parseRoute('/benchmark/20261220_140301')).toEqual({ kind: 'evaluation', tab: 'models', id: '20261220_140301' })
  })
})
