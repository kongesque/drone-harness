import { describe, expect, it } from 'vitest'
import { fetchDroneNearby } from './drone.ts'

const answer = (status: number, body: unknown) => (async () => new Response(JSON.stringify(body), { status })) as typeof fetch

describe('fetchDroneNearby', () => {
  it('reads whether the drone is nearby', async () => {
    expect(await fetchDroneNearby(2000, answer(200, { nearby: true }))).toBe(true)
    expect(await fetchDroneNearby(2000, answer(200, { nearby: false }))).toBe(false)
  })

  it('says null when the flight server does not answer or answers oddly', async () => {
    expect(await fetchDroneNearby(2000, answer(404, {}))).toBeNull()
    expect(await fetchDroneNearby(2000, answer(200, { nearby: 'yes' }))).toBeNull()
    expect(await fetchDroneNearby(2000, (async () => { throw new Error('down') }) as typeof fetch)).toBeNull()
  })
})
