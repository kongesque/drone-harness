import type { BenchmarkRun, BenchmarkStatus, FailedCheck } from '@/sources/benchmarks'
import { modelName } from '@/lib/models'

/** Words for the Benchmark page. Kept free of React so they can be tested. */

export const STATUS_LABEL: Record<BenchmarkStatus, string> = {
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
  return whole > 0 ? `${Math.round((part / whole) * 100)}%` : '—'
}

/** "340 / 375 · 91%" */
export function score(passed: number, total: number): string {
  return `${passed} / ${total} · ${percent(passed, total)}`
}

/** "Dec 20, 14:03", from the start time, or from the folder name when that is all there is. */
export function runDate(run: Pick<BenchmarkRun, 'id' | 'started'>, locale?: string): string {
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

/** "1 h 12 min", "8 min", "40 s" */
export function duration(seconds: number): string {
  const s = Math.max(0, Math.round(seconds))
  if (s < 60) return `${s} s`
  const minutes = Math.round(s / 60)
  if (minutes < 60) return `${minutes} min`
  const hours = Math.floor(minutes / 60)
  const rest = minutes % 60
  return rest === 0 ? `${hours} h` : `${hours} h ${rest} min`
}

/** "TT suite · Agentic · deepseek-flash" */
export function runSetup(run: Pick<BenchmarkRun, 'suite' | 'mode' | 'model'> & { thinking?: BenchmarkRun['thinking'] }): string {
  return [
    run.suite === 'full' ? 'Full-length suite' : 'TT suite',
    run.mode === 'one_shot' ? 'One-shot' : run.mode === 'agentic' ? 'Agentic' : null,
    run.model && modelName(run.model),
    run.thinking && run.thinking !== 'instant' ? `${categoryLabel(run.thinking)} thinking` : null,
  ]
    .filter(Boolean)
    .join(' · ')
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
  typeof value === 'number' ? `${Number(value.toFixed(2))}${unit === '°' ? '' : ' '}${unit}` : '—'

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
