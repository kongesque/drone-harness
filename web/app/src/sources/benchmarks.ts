import type { ThinkingEffort } from '@/events/types'

/**
 * Baseline runs on a benchmark server (`--baseline`; server/src/drone_harness/eval/results.py):
 * the Talk-to-Fly scenarios flown in the simulator and graded from ground truth. The page starts
 * and deletes runs with `benchmark.start` and `benchmark.delete`.
 */

export const BENCHMARKS_PATH = '/api/ui/benchmarks'

export type BenchmarkStatus = 'running' | 'completed' | 'cancelled' | 'error' | 'interrupted'

export interface CategoryScore {
  total: number
  passed: number
  strictPassed: number
}

export interface BenchmarkRun {
  /** The folder name: the start time, YYYYMMDD_HHMMSS. */
  id: string
  status: BenchmarkStatus
  suite: 'tt' | 'full'
  mode: 'agentic' | 'one_shot' | null
  model: string | null
  /** The planner's thinking level; null in runs from before it was recorded. */
  thinking: ThinkingEffort | null
  /** Seconds since the epoch. */
  started: number | null
  scenarioCount: number
  repetitions: number
  total: number
  completed: number
  passed: number
  /** Passed, and the flown path also followed a reference plan in order. */
  strictPassed: number
  providerErrors: number
  byCategory: Record<string, CategoryScore>
  elapsedS: number
  /** The episode being flown, while the run is going. */
  current: { index: number; repetition: number; id: string; category: string; command: string } | null
  /** A stop was requested while the run is still landing. */
  cancelRequested?: boolean
  error: string | null
}

export interface FailedCheck {
  name: string
  target: number | boolean | null
  observed: number | boolean | null
}

export interface BenchmarkEpisode {
  index: number
  repetition: number
  scenario: string
  category: string
  command: string
  passed: boolean
  strictPassed: boolean
  pathDistanceM: number | null
  runResult: string | null
  providerError: boolean
  plan: string | null
  summary: string
  llmCalls: number
  wallS: number
  failedChecks: FailedCheck[]
}

export interface BenchmarkList {
  /** The run still going, if any. */
  active: string | null
  /** The benchmark server's default planner model, if configured. */
  model: string | null
  /** The benchmark server's default thinking level, if configured. */
  thinking: ThinkingEffort | null
  runs: BenchmarkRun[]
}

export interface BenchmarkDetail {
  run: BenchmarkRun
  episodes: BenchmarkEpisode[]
}

export class BenchmarkNotFoundError extends Error {
  readonly notFound = true
}

export function isNotFoundError(error: unknown): boolean {
  return error instanceof BenchmarkNotFoundError
}

async function getJson<T>(path: string, fetcher: typeof fetch, missing: string): Promise<T> {
  const response = await fetcher(path)
  if (response.status === 404) throw new BenchmarkNotFoundError(missing)
  if (!response.ok) throw new Error(`The flight server answered ${response.status}.`)
  return (await response.json()) as T
}

export async function fetchBenchmarks(fetcher: typeof fetch = fetch): Promise<BenchmarkList> {
  const body = await getJson<Partial<BenchmarkList>>(BENCHMARKS_PATH, fetcher, 'This flight server has no benchmarks.')
  return {
    active: body.active ?? null,
    model: typeof body.model === 'string' && body.model ? body.model : null,
    thinking: body.thinking ?? null,
    runs: body.runs ?? [],
  }
}

export async function fetchBenchmark(id: string, fetcher: typeof fetch = fetch): Promise<BenchmarkDetail> {
  return getJson<BenchmarkDetail>(`${BENCHMARKS_PATH}/${encodeURIComponent(id)}`, fetcher, 'That run no longer exists.')
}
