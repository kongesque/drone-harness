import { describe, expect, it } from 'vitest'
import { parseEventLine, parseEventLog } from './parse.ts'

describe('parseEventLine', () => {
  it('accepts a known event with seq and t', () => {
    const event = parseEventLine('{"seq":1,"t":0,"type":"link.status","link":"ui_pi","state":"ok"}')
    expect(event.type).toBe('link.status')
  })

  it('rejects an unknown event type', () => {
    expect(() => parseEventLine('{"seq":1,"t":0,"type":"made.up"}')).toThrow(/Unknown event type/)
  })

  it('rejects an event without numeric seq or t', () => {
    expect(() => parseEventLine('{"type":"link.status"}')).toThrow(/seq or t/)
  })

  it('rejects non-object JSON', () => {
    expect(() => parseEventLine('42')).toThrow(/not an object/)
  })
})

describe('parseEventLog', () => {
  it('ignores blank lines', () => {
    const text = [
      '{"seq":1,"t":0,"type":"link.status","link":"ui_pi","state":"ok"}',
      '',
      '{"seq":2,"t":5,"type":"link.status","link":"pi_drone","state":"ok"}',
      '',
    ].join('\n')
    expect(parseEventLog(text)).toHaveLength(2)
  })
})
