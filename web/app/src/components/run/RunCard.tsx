import { ChevronDown, ChevronRight } from 'lucide-react'
import { useState, type ReactNode } from 'react'
import { FOCUS_RING } from '@/components/ui/surface'
import { formatElapsed } from '@/lib/labels'
import { cn } from '@/lib/utils'
import { useRun } from '@/store/hooks'
import { QuestionThread } from './QuestionThread'
import { RunReport } from './RunReport'
import { RunStatus } from './RunStatus'
import { TaskRow } from './TaskRow'

/** Grows from nothing to its height as it appears, so the status line eases down instead of jumping. */
function Reveal({ show, children }: { show: boolean; children: ReactNode }) {
  return (
    <div
      className={cn(
        'grid transition-[grid-template-rows,opacity] duration-300 ease-soft motion-reduce:transition-none',
        show ? 'grid-rows-[1fr] opacity-100' : 'grid-rows-[0fr] opacity-0',
      )}
    >
      <div className="min-h-0 overflow-hidden">{children}</div>
    </div>
  )
}

/**
 * "Worked for 4m 29s", above the answer once the run ends: the toggle for the steps below it. It
 * reads as plain text until you point at it; then a chevron appears, right while folded and down
 * while open.
 */
function WorkedFor({ totalMs, open, toggle }: { totalMs: number; open: boolean; toggle: () => void }) {
  const Chevron = open ? ChevronDown : ChevronRight
  return (
    <button
      type="button"
      aria-expanded={open}
      onClick={toggle}
      className={cn(
        'group flex items-center gap-1.5 rounded-row text-left text-text-secondary transition-[color,margin] duration-[120ms] ease-out hover:text-foreground',
        // Open, the steps are 12 px below it; folded, the answer follows at the report's own gap.
        open && 'mb-3',
        FOCUS_RING,
      )}
    >
      Worked for {formatElapsed(totalMs)}
      <Chevron
        className="size-4 shrink-0 text-muted-foreground opacity-0 transition-opacity duration-[120ms] ease-out group-hover:opacity-100 group-focus-visible:opacity-100"
        aria-hidden
      />
    </button>
  )
}

/**
 * One run of the agent, as the agent's answer, under your message. No header: the model is in the
 * message box and the order is the thread's. While the run goes, one status line says what the
 * agent is doing (planning, the step under way, replanning); when the plan arrives it is revealed
 * above that line: a sentence on the plan and the steps in a plain list, with any diagnosis and
 * correction under the step they belong to. When the run ends the report closes it, and a
 * successful run's steps fold away behind a "Worked for 4m 29s" line above the answer, with a
 * chevron that shows on hover. A run that failed or was stopped keeps them open, since that is
 * where its diagnosis is.
 */
export function RunCard({ runId, number }: { runId: string; number: number }) {
  const fault = useRun(runId, (run) => run.fault)
  const order = useRun(runId, (run) => run.taskOrder)
  const rationale = useRun(runId, (run) => run.planRationale)
  const outcome = useRun(runId, (run) => run.finished?.outcome)
  const totalMs = useRun(runId, (run) => run.finished?.stats.totalMs)
  const hasPlan = !!order && order.length > 0
  // null: follow the outcome (open while it runs, folded once it succeeds); a click decides after.
  const [stepsChoice, setStepsChoice] = useState<boolean | null>(null)
  const stepsOpen = stepsChoice ?? outcome !== 'success'

  return (
    <section id={`run-${runId}`} aria-label={`Run ${number}`}>
      {fault && (
        <p className="mb-3 flex items-center gap-2 text-text-secondary">
          <span className="size-1.5 shrink-0 rounded-full bg-warn" aria-hidden />
          Fault injected: {fault.label}
        </p>
      )}

      <QuestionThread runId={runId} />

      {hasPlan && totalMs !== undefined && (
        <WorkedFor totalMs={totalMs} open={stepsOpen} toggle={() => setStepsChoice(!stepsOpen)} />
      )}

      <Reveal show={hasPlan && stepsOpen}>
        {/* Missions saved earlier carry the plan's DSL as its rationale; the steps already say it. */}
        {rationale && !rationale.startsWith('Flight plan: ') && <p className="mb-3 leading-6">{rationale}</p>}
        {hasPlan && (
          <ol className="space-y-0.5 rounded-dialog border-[0.5px] border-border px-4 py-3">
            {order.map((taskId) => (
              <TaskRow key={taskId} runId={runId} taskId={taskId} />
            ))}
          </ol>
        )}
      </Reveal>

      <RunStatus runId={runId} />
      <RunReport runId={runId} />
    </section>
  )
}
