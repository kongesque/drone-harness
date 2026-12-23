import type { PlanSetting } from '@/events/types'
import type { AvailableModel, ComparedModel, EvaluationRun, EvaluationStatus, FailedCheck } from '@/sources/evaluation'
import { modelName } from '@/lib/models'

/** Words for the Evaluation page. Kept free of React so they can be tested. */

export const STATUS_LABEL: Record<EvaluationStatus, string> = {
  running: 'Running',
  completed: 'Finished',
  cancelled: 'Stopped',
  error: 'Error',
  interrupted: 'Interrupted',
}

const CATEGORY_ORDER: Record<string, number> = {
  simple: 0,
  compound: 1,
  complex: 2,
}

/** "91%", rounded; a dash before anything has finished. */
export function percent(part: number, whole: number): string {
  return whole > 0 ? `${Math.round((part / whole) * 100)}%` : '–'
}

/** "91–96%", from a 95% interval of 0 to 1. */
export function interval([low, high]: readonly [number, number]): string {
  return `${Math.round(low * 100)}–${Math.round(high * 100)}%`
}

/** Flights before a run's score is shown as a percentage: all 75 scenarios, once. */
export const WHOLE_SUITE = 75

/** Whether a run is large enough for a percentage. Three flights that passed are "3 / 3", not "100%". */
export function countsAsScore(run: Pick<EvaluationRun, 'status' | 'completed'>): boolean {
  return run.status === 'completed' && run.completed >= WHOLE_SUITE
}

/** What went wrong in a run, without the name of the program's error in front. */
export function runError(error: string): string {
  return error.replace(/^\w*(Error|Exception): /, '')
}

/** Every model for the comparison: those with a place in it, then others that are only installed. */
export function comparedModels(compared: readonly ComparedModel[], available: readonly AvailableModel[]): ComparedModel[] {
  const known = new Set(compared.map((model) => model.id))
  return [
    ...compared,
    ...available
      .filter((model) => !known.has(model.id))
      .map(({ id, local }) => ({ id, local, quickCheck: false, plain: null, context: null, harness: null })),
  ]
}

/** "Dec 20, 14:03", from the start time, or from the folder name when that is all there is. */
export function runDate(run: Pick<EvaluationRun, 'id' | 'started'>, locale?: string): string {
  let date: Date | null =
    typeof run.started === 'number' && Number.isFinite(run.started) ? new Date(run.started * 1000) : null
  if (date && Number.isNaN(date.getTime())) date = null
  if (!date) {
    const match = /^(\d{4})(\d{2})(\d{2})_(\d{2})(\d{2})(\d{2})$/.exec(run.id)
    if (match) {
      const [, y, mo, d, h, mi, s] = match.map(Number)
      date = new Date(y, mo - 1, d, h, mi, s)
    }
  }
  if (!date || Number.isNaN(date.getTime())) return run.id
  return date.toLocaleString(locale, { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit', hour12: false })
}

/** The plan settings, each with one layer more than the one before. The last is LLM + Context + Feedback, the whole harness. */
export const PLANS: readonly { value: PlanSetting; label: string }[] = [
  { value: 'plain', label: 'Plain LLM' },
  { value: 'context', label: 'LLM + Context' },
  { value: 'harness', label: '+ Feedback' },
]

/** "deepseek-v4-pro", or "deepseek-v4-pro, plain LLM": what a run flew. `one_shot` is in runs from before the plain LLM. */
export function runTitle(run: Pick<EvaluationRun, 'suite' | 'mode' | 'model'> & { thinking?: EvaluationRun['thinking'] }): string {
  return [
    run.model ? modelName(run.model) : 'Unknown model',
    run.mode === 'plain' && 'plain LLM',
    run.mode === 'context' && 'LLM + context',
    run.mode === 'one_shot' && 'one-shot',
    run.thinking && run.thinking !== 'instant' && `${run.thinking} thinking`,
    run.suite === 'full' && 'full lengths',
  ]
    .filter(Boolean)
    .join(', ')
}

/** "Stopped, 2 of 3 flown", for a run that did not finish. */
export function unfinished(run: Pick<EvaluationRun, 'status' | 'completed' | 'total'>): string {
  return `${STATUS_LABEL[run.status]}, ${run.completed} of ${run.total} flown`
}

/** "Simple", from the server's category id. */
export function categoryLabel(category: string): string {
  return category.charAt(0).toUpperCase() + category.slice(1).replace(/_/g, ' ')
}

/** Orders categories from simple to complex, then alphabetically for any unknown ones. */
export function sortCategories<T>(byCategory: Record<string, T>): [string, T][] {
  return Object.entries(byCategory).sort(([a], [b]) => {
    const ra = CATEGORY_ORDER[a] ?? 99
    const rb = CATEGORY_ORDER[b] ?? 99
    return ra !== rb ? ra - rb : a.localeCompare(b)
  })
}

const ROUTINE_END = /^(The drone has landed\.|The drone is hovering, ready for your next command\.)\s*/
const UNVERIFIED_MOVES = /^\d+ horizontal moves? could not be verified: the TT cannot measure horizontal distance\.\s*/

/**
 * Strips routine end-of-flight chat boilerplate ("The drone has landed." and the TT telemetry
 * disclaimer that simulator ground-truth grading supersedes), keeping failure and rejection notes.
 */
export function episodeNote(summary: string | null | undefined): string {
  const trimmed = summary?.trim() ?? ''
  if (!trimmed || trimmed === 'No run') return ''
  return trimmed.replace(ROUTINE_END, '').replace(UNVERIFIED_MOVES, '').trim()
}

/** Each oracle check: what it measures, whether its target is a floor or a ceiling, and its unit. */
const CHECKS: Record<string, { label: string; bound: 'min' | 'max'; unit: string }> = {
  min_alt_m: { label: 'Highest altitude', bound: 'min', unit: 'm' },
  max_alt_m: { label: 'Highest altitude', bound: 'max', unit: 'm' },
  max_alt_range_m: { label: 'Altitude range', bound: 'max', unit: 'm' },
  min_path_m: { label: 'Path length', bound: 'min', unit: 'm' },
  min_yaw_abs_deg: { label: 'Total turn', bound: 'min', unit: '°' },
  min_hover_s: { label: 'Hover time', bound: 'min', unit: 's' },
  min_end_dist_m: { label: 'End distance from start', bound: 'min', unit: 'm' },
  max_end_dist_m: { label: 'End distance from start', bound: 'max', unit: 'm' },
}

const measure = (value: number | boolean | null, unit: string) =>
  typeof value === 'number' ? `${Number(value.toFixed(2))}${unit === '°' ? '' : ' '}${unit}` : '–'

/**
 * Why a check failed, in a sentence: "Path length: needs at least 1.5 m, flew 0.82 m", or
 * "The plan must use tk".
 */
export function failedCheck(check: FailedCheck): string {
  const known = CHECKS[check.name]
  if (known) {
    const need = known.bound === 'min' ? 'at least' : 'at most'
    return `${known.label}: needs ${need} ${measure(check.target, known.unit)}, flew ${measure(check.observed, known.unit)}`
  }
  const skill = /^(requires|forbids)_(.+)$/.exec(check.name)
  if (skill) return skill[1] === 'requires' ? `The plan must use ${skill[2]}` : `The plan must not use ${skill[2]}`
  return check.name
}

/** Said in the scene until the first flight: a local model can take a minute to load. */
export const runWords = (run: EvaluationRun): string | undefined => (run.loadingModel ? 'Loading the model…' : undefined)
