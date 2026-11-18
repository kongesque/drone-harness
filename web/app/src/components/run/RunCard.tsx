import type { ReactNode } from 'react'
import { formatModel } from '@/lib/labels'
import { cn } from '@/lib/utils'
import { useRun } from '@/store/hooks'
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
 * One run of the agent, as the agent's answer. From the first moment it says which run this is
 * and whether a fault is being injected, and one status line says what the agent is doing:
 * planning, the step under way, replanning. When the plan arrives it is revealed above that line:
 * a sentence on the plan and the steps in a plain list, with any diagnosis and correction right
 * under the step they belong to. A log sits behind the status line. The report closes the run.
 */
export function RunCard({ runId, number }: { runId: string; number: number }) {
  const model = useRun(runId, (run) => run.model)
  const fault = useRun(runId, (run) => run.fault)
  const order = useRun(runId, (run) => run.taskOrder)
  const planVersion = useRun(runId, (run) => run.plan?.version)
  const rationale = useRun(runId, (run) => run.planRationale)
  const modelLabel = formatModel(model)
  const hasPlan = !!order && order.length > 0

  return (
    <section id={`run-${runId}`} aria-label={`Run ${number}`}>
      <header className="flex flex-wrap items-baseline gap-x-2 text-xs text-muted-foreground">
        {/* Just the run and, once revised, the plan version. The model is at the right. */}
        <span>
          Run {number}
          {planVersion && planVersion > 1 && <> · plan v{planVersion}</>}
        </span>
        {modelLabel && <span className="ml-auto hidden @lg:inline">{modelLabel}</span>}
      </header>

      {fault && (
        <p className="mt-2 flex items-center gap-2 text-text-secondary">
          <span className="size-1.5 shrink-0 rounded-full bg-warn" aria-hidden />
          Fault injected: {fault.label}
        </p>
      )}

      <Reveal show={hasPlan}>
        {/* Missions saved earlier carry the plan's DSL as its rationale; the steps already say it. */}
        {rationale && !rationale.startsWith('Flight plan: ') && <p className="mt-3 leading-6">{rationale}</p>}
        {hasPlan && (
          <ol className="mt-3 space-y-0.5 rounded-dialog border-[0.5px] border-border px-4 py-3">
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
