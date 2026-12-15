import { describe, expect, it } from 'vitest'
import { useLayoutStore } from '@/store/layout'
import { nextRunThinking } from './responseMode.ts'

describe('response mode', () => {
  it('starts on Instant and sends the selected effort for a supported model', () => {
    expect(useLayoutStore.getState().responseMode).toBe('instant')
    const pro = { id: 'deepseek-v4-pro', supportsThinking: true }
    expect(nextRunThinking(pro, 'instant')).toBe(false)
    for (const effort of ['low', 'high', 'max'] as const) {
      expect(nextRunThinking(pro, effort)).toBe(effort)
    }
    expect(nextRunThinking({ id: 'llama3' }, 'max')).toBe(false)
    expect(nextRunThinking(undefined, 'high')).toBe(false)
  })
})
