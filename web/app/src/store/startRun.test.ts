import { afterEach, describe, expect, it } from 'vitest'
import { setCommandChannel } from '@/commands/channel'
import type { ClientMessage } from '@/events/types'
import { useLayoutStore } from './layout.ts'
import { startRun } from './live.ts'
import { continueMission } from './navigation.ts'

let restore = () => {}
afterEach(() => {
  restore()
  useLayoutStore.setState({ model: null, thinking: null, flightMode: 'sim' })
})

/** Records what was sent; `declines` answers no to that type. */
function channel(declines?: ClientMessage['type']) {
  const sent: ClientMessage[] = []
  restore = setCommandChannel({
    send: (message) => {
      sent.push(message)
      return message.type === declines ? { accepted: false, reason: 'No.' } : { accepted: true }
    },
  })
  return sent
}

describe('startRun', () => {
  it('opens a new mission, then flies with the model and side chosen on the page', async () => {
    const sent = channel()
    useLayoutStore.setState({ model: 'deepseek-v4-pro', thinking: 'high', flightMode: 'real' })
    expect(await startRun('Look around')).toBeNull()
    expect(sent.map((message) => message.type)).toEqual(['chat.new', 'run.start'])
    expect(sent[1]).toMatchObject({ instruction: 'Look around', mode: 'real', model: { id: 'deepseek-v4-pro' }, thinking: 'high' })
  })

  it('does not add the run to a mission that is still going', async () => {
    const sent = channel('chat.new')
    expect(await startRun('Look around')).toBe('No.')
    expect(sent).toHaveLength(1)
  })
})

describe('continueMission', () => {
  it('says why an instruction was declined without leaving the mission on screen', async () => {
    const sent = channel('user.message')
    expect(await continueMission('abc', 'fly on')).toBe('No.')
    expect(sent.map((message) => message.type)).toEqual(['chat.resume', 'user.message'])
  })
})
