import { describe, expect, it } from 'vitest'
import { useLayoutStore } from '@/store/layout'
import { nextRunThinking } from './responseMode.ts'

describe('response mode', () => {
  it('starts on Instant and asks for Thinking only when chosen and the next model offers it', () => {
    expect(useLayoutStore.getState().responseMode).toBe('instant')
    expect(nextRunThinking({ id: 'deepseek-flash', supportsThinking: true }, 'thinking')).toBe(true)
    expect(nextRunThinking({ id: 'deepseek-flash', supportsThinking: true }, 'instant')).toBe(false)
    expect(nextRunThinking({ id: 'llama3' }, 'thinking')).toBe(false)
    expect(nextRunThinking(undefined, 'thinking')).toBe(false)
  })
})
