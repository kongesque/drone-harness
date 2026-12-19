import { afterEach, describe, expect, it } from 'vitest'
import { setCommandChannel } from '@/commands/channel'
import type { ClientMessage } from '@/events/types'
import { useDroneSwitchStore } from './droneSwitch.ts'
import { useLayoutStore } from './layout.ts'

let restore = () => {}
afterEach(() => {
  restore()
  useLayoutStore.getState().setFlightMode('sim')
  useDroneSwitchStore.setState({ connecting: false, problem: null, armed: true })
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

  it('moves for the user only as far as the server did, and says nothing when it did not', async () => {
    channel(async (mode) => (mode === 'real' ? { accepted: false, reason: 'Drone not connected.' } : { accepted: true }))
    expect(await useDroneSwitchStore.getState().move('real')).toBe(false)
    expect(useLayoutStore.getState().flightMode).toBe('sim')
    expect(useDroneSwitchStore.getState()).toMatchObject({ connecting: false, problem: null })
    useLayoutStore.getState().setFlightMode('real')
    expect(await useDroneSwitchStore.getState().move('sim')).toBe(true)
    expect(useLayoutStore.getState().flightMode).toBe('sim')
  })

  it('moves to the drone when it shows up, unless Simulator was chosen by hand', async () => {
    channel(async () => ({ accepted: true }))
    expect(useDroneSwitchStore.getState().armed).toBe(true)
    await useDroneSwitchStore.getState().choose('sim')
    expect(useDroneSwitchStore.getState().armed).toBe(false)
  })
})
