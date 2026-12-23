import { describe, expect, it } from 'vitest'
import { chatPath, parseRoute } from './routes.ts'

describe('routes', () => {
  it('reads a chat id from /c/<id>, with or without a trailing slash', () => {
    expect(parseRoute('/c/778e73f32dc3')).toEqual({ kind: 'chat', id: '778e73f32dc3' })
    expect(parseRoute('/c/778e73f32dc3/')).toEqual({ kind: 'chat', id: '778e73f32dc3' })
  })

  it('treats everything else as home', () => {
    for (const path of ['/', '', '/c', '/c/', '/c/a/b', '/other', '/c/%E0%A4%A', '/evaluation', '/evaluation/feedback', '/benchmark/20261220_140301']) {
      expect(parseRoute(path)).toEqual({ kind: 'home' })
    }
  })

  it('round-trips ids, escaping what needs it', () => {
    expect(chatPath('abc123')).toBe('/c/abc123')
    expect(parseRoute(chatPath('a b/c'))).toEqual({ kind: 'chat', id: 'a b/c' })
  })
})
