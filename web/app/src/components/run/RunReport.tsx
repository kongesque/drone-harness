import { CircleCheck, CircleMinus, CircleX, type LucideIcon } from 'lucide-react'
import type { RunOutcome } from '@/events'
import { OUTCOME_LABEL, formatMs } from '@/lib/labels'
import { cn } from '@/lib/utils'
import { useRun } from '@/store/hooks'
import { useEntrance } from './entrance'
import { TASK_INDENT } from './taskIndent'

const plural = (count: number, word: string) => `${count} ${word}${count === 1 ? '' : 's'}`

/** Text from missions saved before the server stopped repeating what the verdict line says. */
const cleanTruth = (detail: string) => detail.replace(/^Simulator ground truth:\s*/i, '')
const cleanReport = (report: string) => report.replace(/^(Done|Stopped by the operator)\.\s*/, '')
/** The detail as the end of a sentence, after what it is about: ": landed safely." or just ".". */
const ending = (detail: string | undefined) => {
  const text = detail && cleanTruth(detail).replace(/\.$/, '')
  return text ? `: ${text.charAt(0).toLowerCase()}${text.slice(1)}.` : '.'
}

/** The outcome's icon, in its state color. The word beside it says the same. */
const OUTCOME_ICON: Record<RunOutcome, { Icon: LucideIcon; color: string }> = {
  success: { Icon: CircleCheck, color: 'text-ok' },
  failed: { Icon: CircleX, color: 'text-danger' },
  aborted: { Icon: CircleMinus, color: 'text-warn' },
  stopped: { Icon: CircleMinus, color: 'text-warn' },
}

/**
 * The end of a run, lined up with the steps: the outcome with its icon, the one line in full
 * strength; the agent's own summary; what the simulator's ground truth says; and where
 * the time went. When the run reported success and the ground truth disagrees, that is the
 * headline (a silent failure). Counts that are zero are left out.
 */
export function RunReport({ runId }: { runId: string }) {
  const finished = useRun(runId, (run) => run.finished)
  const entrance = useEntrance('motion-safe:animate-in motion-safe:fade-in motion-safe:duration-300')
  if (!finished) return null

  const { outcome, truthDetail, report, stats } = finished
  // A run you stopped is not judged against its plan: it was never meant to reach the end.
  const truth = outcome === 'stopped' ? null : finished.truth
  const goalMet = truth === 'success'
  const silentFailure = outcome === 'success' && truth === 'failed'
  const { Icon, color } = OUTCOME_ICON[silentFailure ? 'failed' : outcome]
  const verdict =
    truth === null
      ? null
      : silentFailure
        ? `Reported success, but the simulator shows the goal was not met${ending(truthDetail)}`
        : goalMet && outcome === 'success'
          ? `Confirmed by the simulator${ending(truthDetail)}`
          : `The simulator shows the goal was ${goalMet ? '' : 'not '}met${ending(truthDetail)}`
  // Where the time went, in words: the model's thinking, then the flight. A part that did not
  // happen (an explicit /dsl plan needs no LLM; a refused plan never flies) is left out.
  const facts = [
    stats.llmMs > 0 && `Planned in ${formatMs(stats.llmMs)}`,
    stats.flightMs > 0 && `Flew for ${formatMs(stats.flightMs)}`,
    stats.corrections > 0 && plural(stats.corrections, 'correction'),
    stats.safetyRejections > 0 && plural(stats.safetyRejections, 'safety rejection'),
  ].filter(Boolean)

  return (
    <div className={cn('mt-4 space-y-1', entrance)}>
      <p className={cn('flex items-center gap-3 font-medium', silentFailure && 'text-danger')}>
        <Icon className={cn('size-[18px] shrink-0 p-px', color)} strokeWidth={1.75} aria-hidden />
        {silentFailure ? 'Silent failure' : OUTCOME_LABEL[outcome]}
      </p>
      <div className={TASK_INDENT}>
        {cleanReport(report) && <p className="leading-6 text-text-secondary">{cleanReport(report)}</p>}
        {verdict && (
          <p className={cn('leading-6', silentFailure ? 'text-foreground' : 'text-text-secondary')}>{verdict}</p>
        )}
        {facts.length > 0 && <p className="pt-1 text-xs tabular-nums text-muted-foreground">{facts.join(' · ')}</p>}
      </div>
    </div>
  )
}
