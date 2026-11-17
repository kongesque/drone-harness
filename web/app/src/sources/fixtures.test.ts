import { describe, expect, it } from 'vitest'
import { describeFixtures, findFixtureByInstruction } from './fixtures.ts'

describe('describeFixtures', () => {
  const summaries = describeFixtures()

  it('has one summary per recording, in the demo order', () => {
    expect(summaries.map((s) => s.name)).toEqual([
      'partial-rotation.llm-replan',
      'partial-rotation.open-loop',
      'limit-conflict.rule-based',
      'sim-square.rule-based',
    ])
  })

  it('reads the instruction and strategy from the recording itself', () => {
    expect(summaries[0]).toMatchObject({
      title: 'Partial rotation · LLM replan',
      instruction: 'Take off, go up 50 cm, rotate right 90 degrees, then land.',
      strategy: 'llm_replan',
    })
    expect(summaries[2]).toMatchObject({ strategy: 'rule_based' })
    expect(summaries.every((s) => s.instruction.length > 0)).toBe(true)
  })
})

describe('findFixtureByInstruction', () => {
  it('matches the exact instruction', () => {
    expect(findFixtureByInstruction('Go up 2 m, rotate right 90 degrees, then land.')).toBe(
      'limit-conflict.rule-based',
    )
  })

  it('ignores case, punctuation, and extra spaces, and reads ° as degrees', () => {
    expect(findFixtureByInstruction('  take off,  go up 50 CM  rotate right 90° then land ')).toBe(
      'partial-rotation.llm-replan',
    )
  })

  it('prefers the LLM-replan recording when several share the instruction', () => {
    expect(findFixtureByInstruction('Take off, go up 50 cm, rotate right 90 degrees, then land.')).toBe(
      'partial-rotation.llm-replan',
    )
  })

  it('finds nothing for an unknown or empty instruction', () => {
    expect(findFixtureByInstruction('fly forward ten metres')).toBeUndefined()
    expect(findFixtureByInstruction('   ')).toBeUndefined()
  })
})
