import { describe, expect, it } from 'vitest'
import { cn } from '@/lib/utils'

// Smoke test: proves Vitest runs and the `@/` alias resolves. Replace with real tests
// (event reducer, fixtures) once src/events exists.
describe('cn', () => {
  it('merges class names and resolves Tailwind conflicts', () => {
    const classes = ['px-2', undefined, 'px-4']
    expect(cn(...classes)).toBe('px-4')
  })
})
