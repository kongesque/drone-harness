import { describe, expect, it } from 'vitest'
import { benchmarkPath, chatPath, parseRoute } from './routes.ts'

describe('routes', () => {
  it('reads a chat id from /c/<id>, with or without a trailing slash', () => {
    expect(parseRoute('/c/778e73f32dc3')).toEqual({ kind: 'chat', id: '778e73f32dc3' })
    expect(parseRoute('/c/778e73f32dc3/')).toEqual({ kind: 'chat', id: '778e73f32dc3' })
  })

  it('treats everything else as home', () => {
    for (const path of ['/', '', '/c', '/c/', '/c/a/b', '/other', '/c/%E0%A4%A', '/benchmarks', '/benchmark/a/b']) {
      expect(parseRoute(path)).toEqual({ kind: 'home' })
    }
  })

  it('round-trips ids, escaping what needs it', () => {
    expect(chatPath('abc123')).toBe('/c/abc123')
    expect(parseRoute(chatPath('a b/c'))).toEqual({ kind: 'chat', id: 'a b/c' })
  })

  it('reads the benchmark list and one run', () => {
    expect(parseRoute('/benchmark')).toEqual({ kind: 'benchmark', id: null })
    expect(parseRoute('/benchmark/')).toEqual({ kind: 'benchmark', id: null })
    expect(parseRoute('/benchmark/20261220_140301')).toEqual({ kind: 'benchmark', id: '20261220_140301' })
    expect(benchmarkPath()).toBe('/benchmark')
    expect(parseRoute(benchmarkPath('20261220_140301'))).toEqual({ kind: 'benchmark', id: '20261220_140301' })
  })
})
