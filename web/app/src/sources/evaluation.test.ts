import { describe, expect, it } from 'vitest'
import { fetchModels, fetchRun, fetchRuns, isNotFoundError } from './evaluation.ts'

const answer = (status: number, body: unknown) =>
  (async () => new Response(JSON.stringify(body), { status })) as unknown as typeof fetch

describe('evaluation source', () => {
  it('lists runs and server defaults with safe fallbacks when empty', async () => {
    expect(await fetchRuns(answer(200, {}))).toEqual({ active: null, model: null, thinking: null, plan: 'harness', runs: [] })
    expect(await fetchRuns(answer(200, { active: '20261220_140301', model: 'deepseek-v4-pro', thinking: 'high', plan: 'first-plan', runs: [] }))).toEqual({
      active: '20261220_140301',
      model: 'deepseek-v4-pro',
      thinking: 'high',
      plan: 'first-plan',
      runs: [],
    })
    const missing = await fetchRuns(answer(404, {})).catch((error: unknown) => error)
    expect(isNotFoundError(missing)).toBe(true)
    expect((missing as Error).message).toMatch(/no evaluation page/)
    const unavailable = await fetchRuns(answer(503, {})).catch((error: unknown) => error)
    expect(isNotFoundError(unavailable)).toBe(false)
    expect((unavailable as Error).message).toMatch(/503/)
  })

  it('loads one run or flags a missing run as not found', async () => {
    const detail = await fetchRun('20261220_140301', answer(200, { run: { id: '20261220_140301' }, episodes: [] }))
    expect(detail.run.id).toBe('20261220_140301')
    const missing = await fetchRun('20261220_000000', answer(404, {})).catch((error: unknown) => error)
    expect(isNotFoundError(missing)).toBe(true)
    expect((missing as Error).message).toMatch(/no longer exists/)
  })

  it('lists the models, none when the server names none', async () => {
    const models = [{ id: 'ollama/m', local: true, available: false, reason: 'Not downloaded' }]
    expect(await fetchModels(answer(200, { models }))).toEqual(models)
    expect(await fetchModels(answer(200, {}))).toEqual([])
  })
})
