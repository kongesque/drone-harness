/** Small pure helpers for the hand-rolled SVG charts. No chart library is used. */

export type Domain = readonly [number, number]
export type Point = readonly [number, number]

/** Maps a value from a domain onto a range. A zero-width domain maps to the middle of the range. */
export function scaleLinear(domain: Domain, range: Domain): (value: number) => number {
  const [d0, d1] = domain
  const [r0, r1] = range
  const span = d1 - d0
  if (span === 0) return () => (r0 + r1) / 2
  return (value) => r0 + ((value - d0) / span) * (r1 - r0)
}

/**
 * A y-domain that fits the values (and any `include` values), is never narrower than
 * `minSpan`, has `padding` on both ends, and never goes below `clampLow`.
 */
export function paddedDomain(
  values: readonly number[],
  options: { minSpan: number; padding: number; include?: readonly number[]; clampLow?: number },
): [number, number] {
  const all = [...values, ...(options.include ?? [])]
  let low = all.length > 0 ? Math.min(...all) : 0
  let high = all.length > 0 ? Math.max(...all) : options.minSpan
  if (high - low < options.minSpan) {
    const middle = (high + low) / 2
    low = middle - options.minSpan / 2
    high = middle + options.minSpan / 2
  }
  low -= options.padding
  high += options.padding
  if (options.clampLow !== undefined) low = Math.max(low, options.clampLow)
  return [low, high]
}

/** An SVG path through the points, rounded to one decimal. Empty input gives an empty path. */
export function linePath(points: readonly Point[]): string {
  if (points.length === 0) return ''
  const round = (value: number) => Math.round(value * 10) / 10
  return points.map(([x, y], index) => `${index === 0 ? 'M' : 'L'}${round(x)} ${round(y)}`).join(' ')
}

/** At most `max` items, evenly spaced, always keeping the first and last. */
export function decimate<T>(items: readonly T[], max: number): T[] {
  if (items.length <= max || max < 2) return items.slice()
  const result: T[] = []
  const step = (items.length - 1) / (max - 1)
  for (let i = 0; i < max; i++) result.push(items[Math.round(i * step)])
  return result
}

/** Tick positions (in ms) for a time axis: round steps in seconds, at most `maxTicks` of them. */
export function timeTicks(durationMs: number, maxTicks: number): number[] {
  const steps = [1, 2, 5, 10, 15, 30, 60, 120, 300]
  const seconds = durationMs / 1000
  const step = steps.find((candidate) => seconds / candidate <= maxTicks) ?? steps[steps.length - 1]
  const ticks: number[] = []
  for (let s = 0; s <= seconds + 1e-9; s += step) ticks.push(s * 1000)
  return ticks
}

const TICK_STEPS = [1, 2, 5, 10, 20, 25, 50, 100, 200, 250, 500, 1000, 2000, 5000]

/**
 * Round tick values inside a y-domain: multiples of a round step, at most `maxTicks` of them, so
 * an axis reads 0, 100, 200 rather than 0, 128, 256. Pass `steps` for a unit with its own round
 * numbers (degrees: 15, 30, 45, 90).
 */
export function niceTicks(domain: Domain, maxTicks: number, steps: readonly number[] = TICK_STEPS): number[] {
  const [low, high] = domain
  const span = high - low
  if (!(span > 0)) return [Math.round(low)]
  const step = steps.find((candidate) => span / candidate <= maxTicks - 1) ?? steps[steps.length - 1]
  const ticks: number[] = []
  for (let value = Math.ceil(low / step) * step; value <= high + 1e-9; value += step) ticks.push(value + 0) // + 0 turns -0 into 0
  return ticks
}
