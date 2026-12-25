import { describe, expect, it } from 'vitest'
import type { ModelInfo, ModelSetup } from '@/events/types'
import { keepOffered, levelLabel, nextModel, offered, shortName } from './models'

const model = (id: string, more: Partial<ModelInfo> = {}): ModelInfo => ({
  id, name: id, detail: '', thinking: ['instant'], usual: 'instant', on: true, ...more,
})
const provider = (id: string, models: ModelInfo[]) => ({ id, name: id, url: '', key: null, problem: null, models })
const setup: ModelSetup = {
  default: 'flash',
  presets: [],
  providers: [
    provider('deepseek', [model('flash', { thinking: ['instant', 'low', 'high', 'max'] })]),
    provider('ollama', [model('ollama/gemma', { thinking: ['instant', 'on'] }), model('ollama/off', { on: false })]),
    provider('empty', [model('empty/a', { on: false })]),
  ],
}

describe('the model for the next request', () => {
  it('offers only the models turned on', () => {
    expect(offered(setup).map((p) => [p.id, p.models.length])).toEqual([['deepseek', 1], ['ollama', 1]])
  })

  it('starts at the default and follows the choice', () => {
    expect(nextModel(setup, null, null)?.model.id).toBe('flash')
    expect(nextModel(setup, 'ollama/gemma', 'on')).toMatchObject({ model: { id: 'ollama/gemma' }, thinking: 'on' })
    expect(nextModel({ ...setup, providers: [] }, null, null)).toBeNull()
  })

  it('drops a level the model does not have, and a model turned off', () => {
    expect(nextModel(setup, 'ollama/gemma', 'max')?.thinking).toBe('instant')
    expect(keepOffered(setup, 'ollama/gemma', 'max')).toEqual({ model: 'ollama/gemma', thinking: null })
    expect(keepOffered(setup, 'ollama/off', 'high')).toEqual({ model: null, thinking: 'high' })
    expect(keepOffered(null, 'x', 'high')).toEqual({ model: 'x', thinking: 'high' })
  })
})

it('names levels as the model has them', () => {
  expect(levelLabel('instant', ['instant', 'on'])).toBe('Off')
  expect(levelLabel('instant', ['instant', 'low'])).toBe('Instant')
})

it('shortens names for the button', () => {
  const short = (name: string) => shortName({ id: name, name })
  expect(short('deepseek-flash')).toBe('Flash')
  expect(short('OpenAI: GPT-5.6')).toBe('GPT-5.6')
  expect(short('meta-llama/llama-4')).toBe('llama-4')
  expect(short('qwen3.5:9b-q4_K_M')).toBe('qwen3.5:9b')
})
