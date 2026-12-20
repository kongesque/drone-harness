import { describe, expect, it } from 'vitest'
import { fetchBenchmark, fetchBenchmarks } from './benchmarks.ts'

const answer = (status: number, body: unknown) =>
  (async () => new Response(JSON.stringify(body), { status })) as unknown as typeof fetch

describe('benchmarks source', () => {
  it('lists runs with safe defaults when empty', async () => {
    expect(await fetchBenchmarks(answer(200, {}))).toEqual({ active: null, runs: [] })
    await expect(fetchBenchmarks(answer(404, {}))).rejects.toThrow('no benchmarks')
    await expect(fetchBenchmarks(answer(503, {}))).rejects.toThrow('503')
  })

  it('loads one run or reports when it no longer exists', async () => {
    const detail = await fetchBenchmark('20261220_140301', answer(200, { run: { id: '20261220_140301' }, episodes: [] }))
    expect(detail.run.id).toBe('20261220_140301')
    await expect(fetchBenchmark('20261220_000000', answer(404, {}))).rejects.toThrow('no longer exists')
  })
})
