import { describe, expect, it } from 'vitest'
import { sendCommand, setCommandChannel } from './channel.ts'

describe('command channel', () => {
  it('says a request was not accepted when nothing is connected', () => {
    expect(sendCommand({ type: 'safety.release' })).toMatchObject({ accepted: false })
  })

  it('passes requests to the registered channel and returns its answer', () => {
    const seen: string[] = []
    const unregister = setCommandChannel({
      send: (message) => {
        seen.push(message.type)
        return { accepted: true }
      },
    })
    expect(sendCommand({ type: 'safety.release' })).toEqual({ accepted: true })
    expect(seen).toEqual(['safety.release'])
    unregister()
    expect(sendCommand({ type: 'safety.release' })).toMatchObject({ accepted: false })
  })

  it('does not unregister a newer channel when an older one is cleaned up', () => {
    const first = setCommandChannel({ send: () => ({ accepted: true }) })
    const second = setCommandChannel({ send: () => ({ accepted: true, reason: 'second' }) })
    first()
    expect(sendCommand({ type: 'safety.release' })).toMatchObject({ reason: 'second' })
    second()
  })
})
