import { describe, expect, it } from 'vitest'
import { decimate, linePath, niceTicks, paddedDomain, scaleLinear, timeTicks } from './chart.ts'

describe('scaleLinear', () => {
  it('maps a domain onto a range, including inverted ranges', () => {
    expect(scaleLinear([0, 10], [0, 100])(5)).toBe(50)
    expect(scaleLinear([0, 150], [100, 0])(150)).toBe(0)
    expect(scaleLinear([0, 150], [100, 0])(0)).toBe(100)
  })

  it('maps a zero-width domain to the middle of the range', () => {
    expect(scaleLinear([3, 3], [0, 100])(3)).toBe(50)
  })
})

describe('paddedDomain', () => {
  it('pads the values', () => {
    expect(paddedDomain([10, 20], { minSpan: 5, padding: 2 })).toEqual([8, 22])
  })

  it('widens a narrow range to the minimum span, around its middle', () => {
    expect(paddedDomain([50, 52], { minSpan: 100, padding: 0 })).toEqual([1, 101])
  })

  it('includes extra values such as a limit line', () => {
    expect(paddedDomain([60, 130], { minSpan: 50, padding: 5, include: [0, 150] })).toEqual([-5, 155])
  })

  it('never goes below clampLow', () => {
    expect(paddedDomain([60, 130], { minSpan: 50, padding: 5, include: [0, 150], clampLow: 0 })).toEqual([
      0, 155,
    ])
  })

  it('has a sensible domain with no values', () => {
    expect(paddedDomain([], { minSpan: 40, padding: 0 })).toEqual([0, 40])
  })
})

describe('linePath', () => {
  it('builds a path and rounds to one decimal', () => {
    expect(
      linePath([
        [0, 10],
        [5.123, 20.456],
      ]),
    ).toBe('M0 10 L5.1 20.5')
  })

  it('is empty for no points', () => {
    expect(linePath([])).toBe('')
  })
})

describe('decimate', () => {
  const items = Array.from({ length: 1000 }, (_, i) => i)

  it('keeps at most max items and always the first and last', () => {
    const result = decimate(items, 100)
    expect(result).toHaveLength(100)
    expect(result[0]).toBe(0)
    expect(result.at(-1)).toBe(999)
  })

  it('returns a copy unchanged when already short enough', () => {
    const short = [1, 2, 3]
    const result = decimate(short, 10)
    expect(result).toEqual(short)
    expect(result).not.toBe(short)
  })
})

describe('timeTicks', () => {
  it('picks a round step with at most maxTicks ticks', () => {
    expect(timeTicks(12_000, 6)).toEqual([0, 2000, 4000, 6000, 8000, 10_000, 12_000])
    expect(timeTicks(30_000, 4)).toEqual([0, 10_000, 20_000, 30_000])
  })

  it('has just the origin for a zero duration', () => {
    expect(timeTicks(0, 5)).toEqual([0])
  })
})

describe('niceTicks', () => {
  it('picks round values inside the domain', () => {
    expect(niceTicks([0, 256], 4)).toEqual([0, 100, 200])
    expect(niceTicks([-8, 106], 4, [15, 30, 45, 90, 180])).toEqual([0, 45, 90])
  })

  it('has one tick for an empty domain', () => {
    expect(niceTicks([5, 5], 4)).toEqual([5])
  })
})
