import { describe, expect, it } from 'vitest'
import { fetchBenchmark, fetchBenchmarks, isNotFoundError } from './benchmarks.ts'

const answer = (status: number, body: unknown) =>
  (async () => new Response(JSON.stringify(body), { status })) as unknown as typeof fetch

describe('benchmarks source', () => {
  it('lists runs and server defaults with safe fallbacks when empty', async () => {
    expect(await fetchBenchmarks(answer(200, {}))).toEqual({ active: null, model: null, thinking: null, runs: [] })
    expect(await fetchBenchmarks(answer(200, { active: '20261220_140301', model: 'deepseek-v4-pro', thinking: 'high', runs: [] }))).toEqual({
      active: '20261220_140301',
      model: 'deepseek-v4-pro',
      thinking: 'high',
      runs: [],
    })
    const missing = await fetchBenchmarks(answer(404, {})).catch((error: unknown) => error)
    expect(isNotFoundError(missing)).toBe(true)
    expect((missing as Error).message).toMatch(/no benchmarks/)
    const unavailable = await fetchBenchmarks(answer(503, {})).catch((error: unknown) => error)
    expect(isNotFoundError(unavailable)).toBe(false)
    expect((unavailable as Error).message).toMatch(/503/)
  })

  it('loads one run or flags a missing run as not found', async () => {
    const detail = await fetchBenchmark('20261220_140301', answer(200, { run: { id: '20261220_140301' }, episodes: [] }))
    expect(detail.run.id).toBe('20261220_140301')
    const missing = await fetchBenchmark('20261220_000000', answer(404, {})).catch((error: unknown) => error)
    expect(isNotFoundError(missing)).toBe(true)
    expect((missing as Error).message).toMatch(/no longer exists/)
  })
})
