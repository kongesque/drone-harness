import { describe, expect, it } from 'vitest'
import type { NextModel } from '@/events'
import { useLayoutStore } from '@/store/layout'
import { nextRunConfig, nextRunThinking, resolveComposerModel } from './responseMode.ts'

const DEEPSEEK: NextModel = {
  id: 'deepseek-flash',
  supportsThinking: true,
  choices: [
    { id: 'deepseek-flash', label: 'DeepSeek V4.1 Flash', supportsThinking: true },
    { id: 'deepseek-v4-pro', label: 'DeepSeek V4 Pro', supportsThinking: true },
  ],
}

describe('response mode and model selection', () => {
  it('starts on Instant with default model and sends the selected effort for a supported model', () => {
    expect(useLayoutStore.getState().responseMode).toBe('instant')
    expect(useLayoutStore.getState().selectedModel).toBeNull()
    const pro = { id: 'deepseek-v4-pro', supportsThinking: true }
    expect(nextRunThinking(pro, 'instant')).toBe(false)
    for (const effort of ['low', 'high', 'max'] as const) {
      expect(nextRunThinking(pro, effort)).toBe(effort)
    }
    expect(nextRunThinking({ id: 'llama3' }, 'max')).toBe(false)
    expect(nextRunThinking(undefined, 'high')).toBe(false)
  })

  it('resolves catalog choices and snapshots model and effort together', () => {
    expect(resolveComposerModel(DEEPSEEK, null)).toMatchObject({
      id: 'deepseek-flash',
      label: 'DeepSeek V4.1 Flash',
      supportsThinking: true,
    })
    expect(resolveComposerModel(DEEPSEEK, 'deepseek-v4-pro')).toMatchObject({
      id: 'deepseek-v4-pro',
      label: 'DeepSeek V4 Pro',
      supportsThinking: true,
    })
    expect(nextRunConfig(DEEPSEEK, 'deepseek-v4-pro', 'high')).toEqual({
      model: { id: 'deepseek-v4-pro' },
      thinking: 'high',
    })
    expect(nextRunConfig(DEEPSEEK, 'deepseek-flash', 'instant')).toEqual({
      model: { id: 'deepseek-flash' },
      thinking: false,
    })
  })

  it('falls back safely when provider changes, model is unsupported, or unconfigured', () => {
    const compatible: NextModel = { id: 'qwen2.5:14b' }
    expect(resolveComposerModel(compatible, 'deepseek-v4-pro')).toEqual({
      id: 'qwen2.5:14b',
      label: 'qwen2.5:14b',
      supportsThinking: false,
      choices: [],
    })
    expect(nextRunConfig(compatible, 'deepseek-v4-pro', 'max')).toEqual({
      model: { id: 'qwen2.5:14b' },
      thinking: false,
    })
    expect(nextRunConfig(undefined, 'deepseek-v4-pro', 'high')).toEqual({ thinking: false })
  })

  it('keeps a custom configured model available alongside catalog choices', () => {
    const custom: NextModel = {
      id: 'deepseek-custom',
      supportsThinking: true,
      choices: DEEPSEEK.choices,
    }
    const resolved = resolveComposerModel(custom, null)
    expect(resolved?.id).toBe('deepseek-custom')
    expect(resolved?.choices.map((choice) => choice.id)).toEqual([
      'deepseek-flash',
      'deepseek-v4-pro',
      'deepseek-custom',
    ])
  })
})
