import { OUTCOME_LABEL, formatMs } from '@/lib/labels'
import { cn } from '@/lib/utils'
import { useRun } from '@/store/hooks'
import { useEntrance } from './entrance'

const plural = (count: number, word: string) => `${count} ${word}${count === 1 ? '' : 's'}`

/** Text from missions saved before the server stopped repeating what the verdict line says. */
const cleanTruth = (detail: string) => detail.replace(/^Simulator ground truth:\s*/i, '')
const cleanReport = (report: string) => report.replace(/^(Done|Stopped by the operator)\.\s*/, '')
/** A sentence's first letter lowered, to follow a colon. */
const afterColon = (text: string) => text.charAt(0).toLowerCase() + text.slice(1)

/**
 * The end of a run, in three lines: the outcome, with what the simulator's ground truth says
 * beside it; the agent's own summary; and where the time went. A good result is just the word; a
 * dot appears only when something is wrong, so colour keeps meaning "look here". When the
 * reported outcome and ground truth disagree, that is the headline (a silent failure). Counts
 * that are zero are left out.
 */
export function RunReport({ runId }: { runId: string }) {
  const finished = useRun(runId, (run) => run.finished)
  const entrance = useEntrance('motion-safe:animate-in motion-safe:fade-in motion-safe:duration-300')
  if (!finished) return null

  const { outcome, truthDetail, report, stats } = finished
  // A run you stopped is not judged against its plan: it was never meant to reach the end.
  const truth = outcome === 'stopped' ? null : finished.truth
  const tone = outcome === 'success' ? 'ok' : outcome === 'failed' ? 'danger' : 'warn'
  const detail = truthDetail ? afterColon(cleanTruth(truthDetail)) : null
  const goalMet = truth === 'success'
  const agrees = truth !== null && goalMet === (outcome === 'success')
  const silentFailure = outcome === 'success' && truth === 'failed'
  // Where the time went, in words: the model's thinking, then the flight. A part that did not
  // happen (an explicit /dsl plan needs no LLM; a refused plan never flies) is left out.
  const facts = [
    stats.llmMs > 0 && `Planned in ${formatMs(stats.llmMs)}`,
    stats.flightMs > 0 && `Flew for ${formatMs(stats.flightMs)}`,
    stats.corrections > 0 && plural(stats.corrections, 'correction'),
    stats.safetyRejections > 0 && plural(stats.safetyRejections, 'safety rejection'),
  ].filter(Boolean)

  return (
    <div className={cn('mt-3 space-y-2', entrance)}>
      {silentFailure ? (
        <p className="leading-6">
          <span className="font-medium text-danger">Silent failure.</span>{' '}
          <span className="text-text-secondary">
            Reported success, but the simulator shows the goal was not met{detail ? `: ${detail}` : '.'}
          </span>
        </p>
      ) : (
        <p className="leading-6">
          <span className="inline-flex items-center gap-1.5 font-medium">
            {tone !== 'ok' && (
              <span className={cn('size-1.5 rounded-full', tone === 'danger' ? 'bg-danger' : 'bg-warn')} aria-hidden />
            )}
            {OUTCOME_LABEL[outcome]}
          </span>
          {truth !== null && (
            <span className="text-text-secondary">
              {' · '}
              {agrees ? 'Confirmed by the simulator' : 'The simulator shows the goal was met'}
              {detail ? `: ${detail}` : ''}
            </span>
          )}
        </p>
      )}

      {cleanReport(report) && <p className="leading-6 text-text-secondary">{cleanReport(report)}</p>}

      {facts.length > 0 && <p className="text-xs tabular-nums text-muted-foreground">{facts.join(' · ')}</p>}
    </div>
  )
}
