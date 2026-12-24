import { ChevronRight } from 'lucide-react'
import { Fragment, useState, type ReactNode } from 'react'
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
 * "Worked for 4 min 29 s", above the answer once the run ends: the toggle for the steps below it.
 * A quiet chevron turns down while open, matching the rail's collapsible lists.
 */
function WorkedFor({ totalMs, open, toggle }: { totalMs: number; open: boolean; toggle: () => void }) {
  return (
    <button
      type="button"
      aria-expanded={open}
      onClick={toggle}
      className={cn(
        'group flex items-center gap-1 rounded-row text-left text-text-secondary transition-[color,margin] duration-[120ms] ease-out hover:text-foreground',
        // Open, the steps are 12 px below it; folded, the answer follows at the report's own gap.
        open && 'mb-3',
        FOCUS_RING,
      )}
    >
      Worked for {formatElapsed(totalMs)}
      <ChevronRight
        className={cn(
          'size-3.5 shrink-0 text-muted-foreground transition-[rotate,color] duration-200 ease-soft motion-reduce:transition-none group-hover:text-foreground',
          open && 'rotate-90',
        )}
        aria-hidden
      />
    </button>
  )
}

/** Marks where a recovery's own steps begin, under the step that failed and any it replaced. */
function NewPlanLabel() {
  return <li className="mt-3! border-t-[0.5px] border-border pt-3 pb-1 text-xs text-muted-foreground">New plan</li>
}

/**
 * One run of the agent, as the agent's answer, under your message. No header: the model is in the
 * message box and the order is the thread's. While the run goes, one status line says what the
 * agent is doing (planning, the step under way, replanning); when the plan arrives a card grows
 * around that line, with the steps above it and any diagnosis and correction under the step they
 * belong to. The line is the card's last row, so "Approve plan" sits on the plan it approves.
 * When the run ends the report closes it, and a successful run's steps fold away behind a "Worked
 * for 4 min 29 s" line above the answer. A run that failed or was stopped keeps them open, since
 * that is where its diagnosis is.
 */
export function RunCard({ runId, number }: { runId: string; number: number }) {
  const fault = useRun(runId, (run) => run.fault)
  const order = useRun(runId, (run) => run.taskOrder)
  const rationale = useRun(runId, (run) => run.planRationale)
  const outcome = useRun(runId, (run) => run.finished?.outcome)
  const totalMs = useRun(runId, (run) => run.finished?.stats.totalMs)
  // The steps a revised plan starts at. Joined, so a telemetry sample hands out no new value.
  const revisedAt = useRun(runId, (run) =>
    run.taskOrder
      .filter((id, index) => run.tasks[id].introducedIn > Math.max(1, run.tasks[run.taskOrder[index - 1]]?.introducedIn ?? 1))
      .join(),
  )?.split(',')
  const hasPlan = !!order && order.length > 0
  // null: follow the outcome (open while it runs, folded once it succeeds); a click decides after.
  const [stepsChoice, setStepsChoice] = useState<boolean | null>(null)
  const stepsOpen = stepsChoice ?? outcome !== 'success'

  return (
    <section id={`run-${runId}`} aria-label={`Run ${number}`}>
      {fault && (
        <p className="mb-3 flex items-start gap-2 text-text-secondary">
          {/* Centered on the first line (22 px), so a long notice keeps its dot at the top. */}
          <span className="mt-[7px] size-2 shrink-0 rounded-full bg-warn" aria-hidden />
          <span>
            <span className="font-medium text-foreground">Fault injected</span>: {fault.label}
          </span>
        </p>
      )}

      <QuestionThread runId={runId} />

      {hasPlan && totalMs !== undefined && (
        <WorkedFor totalMs={totalMs} open={stepsOpen} toggle={() => setStepsChoice(!stepsOpen)} />
      )}

      {/* Missions saved earlier carry the plan's DSL as its rationale; the steps already say it. */}
      {hasPlan && stepsOpen && rationale && !rationale.startsWith('Flight plan: ') && (
        <p className="mb-3 leading-6">{rationale}</p>
      )}
      <div className={cn(hasPlan && 'overflow-hidden rounded-dialog border-[0.5px]', !stepsOpen && 'border-transparent')}>
        <Reveal show={hasPlan && stepsOpen}>
          {hasPlan && (
            <ol className="space-y-0.5 px-4 py-3">
              {order.map((taskId) => (
                <Fragment key={taskId}>
                  {revisedAt?.includes(taskId) && <NewPlanLabel />}
                  <TaskRow runId={runId} taskId={taskId} />
                </Fragment>
              ))}
            </ol>
          )}
        </Reveal>
        <RunStatus runId={runId} />
      </div>
      <RunReport runId={runId} />
    </section>
  )
}
