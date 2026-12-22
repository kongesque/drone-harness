import { useState } from 'react'
import { Button } from '@/components/ui/button'
import { cn } from '@/lib/utils'
import type { EvaluationRun } from '@/sources/evaluation'
import { useMissionStore } from '@/store/mission'
import { ConfirmButton } from './parts'
import { request } from './server'

/** Under the scene while a run goes: the command being flown, how far the run has got, and how it is scoring. */
export function LiveRun({
  run,
  title,
  open,
  onStopped,
  onDeclined,
}: {
  run: EvaluationRun
  /** Left out where the page's own title says it. */
  title?: string
  open?: () => void
  onStopped?: () => void
  onDeclined: (reason: string | null) => void
}) {
  const [stoppedId, setStoppedId] = useState<string | null>(null)
  // The stream names the flight as it starts, in step with the scene; the run is only asked for now and then.
  const streamed = useMissionStore(({ mission }) =>
    mission.session?.benchmark ? mission.runs[mission.runOrder.at(-1) ?? '']?.instruction : undefined,
  )
  const command = streamed ?? run.current?.command
  const stopping = Boolean(run.cancelRequested) || stoppedId === run.id
  const done = run.total > 0 ? Math.min(1, Math.max(0, run.completed / run.total)) : 0
  return (
    <div className="space-y-3 px-4 py-4">
      <div className="space-y-0.5">
        {title && <p className="truncate">{title}</p>}
        <p className={cn('min-h-[1.375rem] truncate', title && 'text-text-secondary')}>{command}</p>
      </div>
      <div
        role="progressbar"
        aria-label="Flights flown"
        aria-valuemin={0}
        aria-valuemax={run.total}
        aria-valuenow={run.completed}
        className="h-1 overflow-hidden rounded-full bg-accent"
      >
        <div className="h-full rounded-full bg-foreground transition-[width] duration-300 ease-soft" style={{ width: `${done * 100}%` }} />
      </div>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <span className="text-text-secondary tabular-nums">
          {run.completed} of {run.total} flown{run.completed > 0 && `, ${run.strictPassed} on the correct path`}
        </span>
        <div className="flex items-center gap-2">
          {stopping ? (
            <Button variant="secondary" disabled className="font-normal">
              Stopping…
            </Button>
          ) : (
            <ConfirmButton
              label="Stop"
              confirm="Stop run?"
              act={async () => {
                const reason = await request({ type: 'safety.stop', action: 'land' })
                if (reason === null) {
                  setStoppedId(run.id)
                  onStopped?.()
                }
                return reason
              }}
              onDeclined={onDeclined}
            />
          )}
          {open && (
            <Button variant="secondary" className="font-normal" onClick={open}>
              Open
            </Button>
          )}
        </div>
      </div>
    </div>
  )
}
