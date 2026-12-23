import type { PlanSetting, ThinkingEffort } from '@/events/types'

/**
 * What the Evaluation page shows, from a server started with `--baseline`: the runs started from the
 * page (`benchmark.start`, `benchmark.delete`; server/src/drone_harness/eval/results.py), the results of
 * the two experiments (eval/experiments.py), and the models a run can use (eval/catalog.py).
 */

export const EVALUATION_API = '/api/ui/benchmarks'

export type EvaluationStatus = 'running' | 'completed' | 'cancelled' | 'error' | 'interrupted'

export interface CategoryScore {
  total: number
  passed: number
  strictPassed: number
}

/** The scores of some flights of the 75 scenarios. */
export interface Scores {
  completed: number
  /** Did what the request asked for. */
  passed: number
  /** Passed, and the flown path also followed a correct plan in order. The main score. */
  strictPassed: number
  /** The 95% interval of the main score, 0 to 1. It counts scenarios, not their repeats. */
  interval: [number, number]
  byCategory: Record<string, CategoryScore>
}

export interface EvaluationRun extends Scores {
  /** The folder name: the start time, YYYYMMDD_HHMMSS. */
  id: string
  status: EvaluationStatus
  suite: 'tt' | 'full'
  mode: 'agentic' | 'context' | 'plain' | 'one_shot' | null
  model: string | null
  /** The planner's thinking level; null in runs from before it was recorded. */
  thinking: ThinkingEffort | null
  /** Seconds since the epoch. */
  started: number | null
  scenarioCount: number
  repetitions: number
  total: number
  providerErrors: number
  elapsedS: number
  /** The episode being flown, while the run is going. */
  current: { index: number; repetition: number; id: string; category: string; command: string } | null
  /** A local model is still being loaded; nothing has flown yet. */
  loadingModel?: boolean
  /** A stop was requested while the run is still landing. */
  cancelRequested?: boolean
  error: string | null
}

export interface FailedCheck {
  name: string
  target: number | boolean | null
  observed: number | boolean | null
}

export interface EvaluationEpisode {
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

export interface EvaluationList {
  /** The run still going, if any. */
  active: string | null
  /** The server's own model, where a new run starts from. */
  model: string | null
  /** The server's own thinking level. */
  thinking: ThinkingEffort | null
  /** The server's own plan setting. */
  plan: PlanSetting
  runs: EvaluationRun[]
}

export interface EvaluationDetail {
  run: EvaluationRun
  episodes: EvaluationEpisode[]
}

export interface AvailableModel {
  id: string
  /** Runs on this computer, in Ollama. */
  local: boolean
  available: boolean
  /** Why it cannot be used now, in a few words. */
  reason: string | null
}

/** One model in the model comparison. */
export interface ComparedModel {
  id: string
  local: boolean
  /** The scores are from the newest quick check, a few flights only, because there is no run of its own. */
  quickCheck: boolean
  plain: Scores | null
  context: Scores | null
  harness: Scores | null
}

export interface Comparison {
  /** The flights of a whole run, in each setting. */
  flights: number
  models: ComparedModel[]
  /** What is not the same in all whole runs, such as the code version: then they cannot be compared. */
  differs: string[]
}

export interface FeedbackScore {
  passed: number
  total: number
}

/** One strategy in a feedback run: its score, by test, and what it did about the faults. */
export interface FeedbackStrategy extends FeedbackScore {
  id: string
  label: string
  tests: Record<string, FeedbackScore>
  /** Flights it called completed that were not. */
  saidDone: number
  /** Faults it could have noticed, and those it did. None without feedback. */
  faults: number
  noticed: number
  /** Flights without a fault, and those in which it still reported one. */
  clean: number
  falseAlarms: number
  replanned: number
  replannedPassed: number
  /** The extra test with mission pads, counted apart. */
  pads: { once: FeedbackScore; twice: FeedbackScore } | null
  /** The blocked-path test, counted apart, and its parts apart from each other. */
  blocked: {
    parts: Record<string, FeedbackScore & { variants: (FeedbackScore & { label: string })[] }>
    /** Flights that touched what stood in the way, of `total`. */
    collisions: number
    total: number
  } | null
  /** Missions it flew right more, or less, often than the strategy before it. Null for the first. */
  before: { better: number; worse: number; missions: number } | null
}

export interface FeedbackRun {
  /** The folder name, usually the start time. */
  id: string
  model: string | null
  started: number | null
  strategies: FeedbackStrategy[]
}

export interface Feedback {
  tests: { id: string; label: string }[]
  /** The flights of a whole run, for each strategy. */
  flights: number
  /** The parts of the blocked-path test, with the flights of a whole run for each strategy. */
  blockedTests: { id: string; label: string; flights: number }[]
  runs: FeedbackRun[]
}

export class EvaluationNotFoundError extends Error {
  readonly notFound = true
}

export function isNotFoundError(error: unknown): boolean {
  return error instanceof EvaluationNotFoundError
}

async function getJson<T>(path: string, fetcher: typeof fetch, missing: string): Promise<T> {
  const response = await fetcher(path)
  if (response.status === 404) throw new EvaluationNotFoundError(missing)
  if (!response.ok) throw new Error(`The flight server answered ${response.status}.`)
  return (await response.json()) as T
}

export async function fetchRuns(fetcher: typeof fetch = fetch): Promise<EvaluationList> {
  const body = await getJson<Partial<EvaluationList>>(EVALUATION_API, fetcher, 'This flight server has no evaluation page.')
  return {
    active: body.active ?? null,
    model: typeof body.model === 'string' && body.model ? body.model : null,
    thinking: body.thinking ?? null,
    plan: body.plan ?? 'harness',
    runs: body.runs ?? [],
  }
}

export async function fetchRun(id: string, fetcher: typeof fetch = fetch): Promise<EvaluationDetail> {
  return getJson<EvaluationDetail>(`${EVALUATION_API}/${encodeURIComponent(id)}`, fetcher, 'That run no longer exists.')
}

export async function fetchModels(fetcher: typeof fetch = fetch): Promise<AvailableModel[]> {
  const body = await getJson<{ models?: AvailableModel[] }>(`${EVALUATION_API}/models`, fetcher, 'The models could not be listed.')
  return body.models ?? []
}

export async function fetchComparison(fetcher: typeof fetch = fetch): Promise<Comparison> {
  return getJson<Comparison>(`${EVALUATION_API}/comparison`, fetcher, 'The results could not be read.')
}

export async function fetchFeedback(fetcher: typeof fetch = fetch): Promise<Feedback> {
  return getJson<Feedback>(`${EVALUATION_API}/feedback`, fetcher, 'The results could not be read.')
}
