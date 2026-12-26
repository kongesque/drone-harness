import { foundLook, liveObservation, onTheWay, type TaskState } from '@/events'
import { cn } from '@/lib/utils'
import { TASK_STATUS_LABEL, distanceOf, formatValue } from '@/lib/labels'
import { useRun } from '@/store/hooks'
import { useMissionStore } from '@/store/mission'
import { CorrectionCallout, DiagnosisCallout, MissedTarget, RunNotes, SafetyCallout } from './Callouts'
import { useEntrance } from './entrance'
import { SearchView } from './SearchView'
import { StatusIcon } from './StatusIcon'

interface TaskRowProps {
  runId: string
  taskId: string
}

/**
 * The live reading for the task that is running or being verified. It lives inside the task's own
 * row (the number at the right, a thin bar along the bottom edge), never as an extra row, so the
 * list does not grow when a task starts or shrink when it finishes.
 */
function useLiveReading(runId: string, taskId: string, active: boolean) {
  const expected = useRun(runId, (run) => run.tasks[taskId]?.expected)
  // Rounded so the component re-renders only when the visible number changes.
  const reading = useMissionStore((state) => {
    const run = state.mission.runs[runId]
    const task = run?.tasks[taskId]
    if (!run || !task) return null
    const live = liveObservation(run, task)
    return live ? Math.round(live.observed) : null
  })
  if (!active || !expected || reading === null) return null
  // Landing aims at zero, where "47 cm of 0 cm" says nothing: just show where it is.
  if (expected.target <= 0) return { text: formatValue(expected.metric, reading), progress: null }
  return {
    text: `${formatValue(expected.metric, reading)} of ${formatValue(expected.metric, expected.target)}`,
    progress: Math.min(1, Math.max(0, reading / expected.target)),
  }
}

/**
 * What to show on the right of a row. A verified task shows just the reading; any other shows it
 * against the target, as the running task does. A task that missed its target has its numbers under
 * it, larger (MissedTarget), so its row does not repeat them.
 */
function evidenceFor(task: TaskState): string | null {
  if (task.looks?.length && onTheWay(task.looks[0])) {
    const away = distanceOf(foundLook(task.looks))
    return away && (task.status === 'running' || task.status === 'verified') ? `${away} away` : null
  }
  if (task.looks?.length) {
    const found = task.status === 'verified' && foundLook(task.looks)
    if (found) {
      const name = found.verdict?.fits ? found.verdict.wanted : found.seen
      return found.confidence ? `${name} ${Math.round(found.confidence * 100)}%` : `${name}`
    }
    const circle = task.looks.filter((look) => look.look !== null)
    return task.status === 'running' ? `look ${circle.length} of ${task.looks[0].of}` : null
  }
  const { expected, observed } = task
  if (!expected || observed === null || task.status === 'deviated') return null
  const reading = formatValue(expected.metric, observed)
  return task.status === 'verified' ? reading : `${reading} of ${formatValue(expected.metric, expected.target)}`
}

export function TaskRow({ runId, taskId }: TaskRowProps) {
  const task = useRun(runId, (run) => run.tasks[taskId])
  const active = task?.status === 'running' || task?.status === 'verifying'
  const live = useLiveReading(runId, taskId, active)
  const entrance = useEntrance('motion-safe:animate-in motion-safe:fade-in motion-safe:slide-in-from-bottom-1 motion-safe:duration-200')
  if (!task) return null

  // Crossed out only when a new plan took its place; a skipped step just did not run.
  const struck = task.status === 'replaced'
  // Done steps fade to grey; the step that needs a look is the one that is bolder.
  const done = task.status === 'verified' || task.status === 'unverified'
  const emphasized = task.status === 'deviated' || task.status === 'blocked'
  // The icon already says "done", "not verified", "waiting", "working" or "off target"; spell out
  // only what it cannot. "Not verified" repeated on every horizontal move was noise: the outlined
  // tick says it, its tooltip says why, and the report says it once.
  const quietStatus =
    task.status === 'verified' ||
    task.status === 'unverified' ||
    task.status === 'pending' ||
    task.status === 'running' ||
    task.status === 'deviated'
  const evidence = live?.text ?? evidenceFor(task)

  return (
    <li className={cn('space-y-1', task.status === 'deviated' && 'pb-2', entrance)}>
      <div
        // The name and its smaller reading share a baseline; the icon is centered on the line.
        className="relative flex min-h-7 items-baseline gap-3 py-0.5"
        title={task.status === 'unverified' ? 'Done, not verified: basic telemetry cannot confirm this move.' : undefined}
      >
        <StatusIcon status={task.status} className="self-center" />
        <span
          className={cn(
            'min-w-0 flex-1 truncate leading-6',
            emphasized && 'font-medium',
            (done || struck || task.status === 'skipped' || task.status === 'stopped') && 'text-muted-foreground',
            struck && 'line-through',
          )}
        >
          {task.label}
        </span>
        {evidence && (
          <span className="hidden shrink-0 text-xs tabular-nums text-muted-foreground @xs:inline">{evidence}</span>
        )}
        <span className={cn('shrink-0 text-xs text-muted-foreground', quietStatus && 'sr-only')}>
          {TASK_STATUS_LABEL[task.status]}
        </span>
        {live && live.progress !== null && (
          <span className="absolute inset-x-0 bottom-0 h-0.5 overflow-hidden rounded-full bg-muted" aria-hidden>
            <span
              className="block h-full rounded-full bg-foreground/70 transition-[width] duration-200 ease-soft motion-reduce:transition-none"
              style={{ width: `${live.progress * 100}%` }}
            />
          </span>
        )}
      </div>

      {task.looks && <SearchView runId={runId} taskId={taskId} />}
      {task.status === 'deviated' && <MissedTarget task={task} />}
      <SafetyCallout runId={runId} taskId={taskId} />
      <DiagnosisCallout runId={runId} taskId={taskId} />
      <RunNotes runId={runId} taskId={taskId} />
      <CorrectionCallout runId={runId} taskId={taskId} />
    </li>
  )
}
