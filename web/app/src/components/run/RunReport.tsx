import { OUTCOME_LABEL, formatMs } from '@/lib/labels'
import { cn } from '@/lib/utils'
import { useRun } from '@/store/hooks'
import { useEntrance } from './entrance'

const plural = (count: number, word: string) => `${count} ${word}${count === 1 ? '' : 's'}`

/**
 * "Reports  Success": a muted label and the word. A good result is just the word; a dot appears
 * only when something is wrong, so colour keeps meaning "look here".
 */
function Verdict({ label, value, tone }: { label: string; value: string; tone: 'ok' | 'warn' | 'danger' }) {
  return (
    <span className="flex items-center gap-2">
      <span className="text-xs text-muted-foreground">{label}</span>
      <span className="flex items-center gap-1.5 font-medium">
        {tone !== 'ok' && (
          <span className={cn('size-1.5 rounded-full', tone === 'danger' ? 'bg-danger' : 'bg-warn')} aria-hidden />
        )}
        {value}
      </span>
    </span>
  )
}

/**
 * The end of a run: what the system reports, what ground truth says (simulator only), the agent's
 * own summary, and one line on where the time went. When the first two disagree, that is the
 * headline: a silent failure. Counts that are zero are left out.
 */
export function RunReport({ runId }: { runId: string }) {
  const finished = useRun(runId, (run) => run.finished)
  const entrance = useEntrance('motion-safe:animate-in motion-safe:fade-in motion-safe:duration-300')
  if (!finished) return null

  const { outcome, truth, truthDetail, report, stats } = finished
  const silentFailure = outcome === 'success' && truth === 'failed'
  const facts = [
    `LLM ${formatMs(stats.llmMs)}`,
    `flight ${formatMs(stats.flightMs)}`,
    stats.corrections > 0 && plural(stats.corrections, 'correction'),
    stats.safetyRejections > 0 && plural(stats.safetyRejections, 'safety rejection'),
  ].filter(Boolean)

  return (
    <div className={cn('mt-5 space-y-3 border-t-[0.5px] border-border pt-4', entrance)}>
      <div className="flex flex-wrap items-center gap-x-6 gap-y-2">
        <Verdict
          label="Reports"
          value={OUTCOME_LABEL[outcome]}
          tone={outcome === 'success' ? 'ok' : outcome === 'failed' ? 'danger' : 'warn'}
        />
        {truth && (
          <span className="flex items-center gap-3">
            <Verdict label="Ground truth" value={truth === 'success' ? 'Success' : 'Failed'} tone={truth === 'success' ? 'ok' : 'danger'} />
            {truthDetail && <span className="text-xs text-text-secondary">{truthDetail}</span>}
          </span>
        )}
      </div>

      {silentFailure && (
        <p className="leading-6">
          <span className="font-medium text-danger">Silent failure.</span>{' '}
          <span className="text-text-secondary">Reported success, but the goal was not met.</span>
        </p>
      )}

      <p className="leading-6 text-text-secondary">{report}</p>

      <p className="text-xs tabular-nums text-muted-foreground">{facts.join(' · ')}</p>
    </div>
  )
}
