import { afterEach, describe, expect, it } from 'vitest'
import { setCommandChannel } from '@/commands/channel'
import type { ClientMessage } from '@/events/types'
import { useDroneSwitchStore } from './droneSwitch.ts'
import { useLayoutStore } from './layout.ts'

let restore = () => {}
afterEach(() => {
  restore()
  useLayoutStore.getState().setFlightMode('sim')
  useDroneSwitchStore.setState({ connecting: false, problem: null })
})

/** Answers each switch from `reply`, recording what was asked for. */
function channel(reply: (asked: string) => Promise<{ accepted: boolean; reason?: string }>) {
  const asked: string[] = []
  restore = setCommandChannel({
    send: (message: ClientMessage) => {
      if (message.type !== 'drone.switch') throw new Error(message.type)
      asked.push(message.mode)
      return reply(message.mode)
    },
  })
  return asked
}

describe('the Drone | Simulator switch', () => {
  it('keeps the choice and says why the server did not follow', async () => {
    channel(async () => ({ accepted: false, reason: 'Drone not connected.' }))
    await useDroneSwitchStore.getState().choose('real')
    expect(useLayoutStore.getState().flightMode).toBe('real')
    expect(useDroneSwitchStore.getState()).toMatchObject({ connecting: false, problem: 'Drone not connected.' })
  })

  it('asks again for a choice made while it was still connecting', async () => {
    let answer = () => {}
    const asked = channel(
      (mode) =>
        new Promise((resolve) => {
          if (mode === 'real') answer = () => resolve({ accepted: true })
          else resolve({ accepted: true })
        }),
    )
    const first = useDroneSwitchStore.getState().choose('real')
    void useDroneSwitchStore.getState().choose('sim')
    answer()
    await first
    expect(asked).toEqual(['real', 'sim'])
    expect(useDroneSwitchStore.getState()).toMatchObject({ connecting: false, problem: null })
  })
})
