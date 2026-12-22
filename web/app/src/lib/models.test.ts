import { describe, expect, it } from 'vitest'
import { modelName } from './models.ts'

describe('modelName', () => {
  it('shows the picker name for the id the flight server reports', () => {
    expect(modelName('deepseek-flash')).toBe('deepseek-v4.1-flash')
  })

  it('shows a local model by its name in Ollama', () => {
    expect(modelName('ollama/qwen3.5:9b-q4_K_M')).toBe('qwen3.5:9b-q4_K_M')
  })

  it('shows an unknown id as it is', () => {
    expect(modelName('deepseek-v4-pro')).toBe('deepseek-v4-pro')
  })
})
