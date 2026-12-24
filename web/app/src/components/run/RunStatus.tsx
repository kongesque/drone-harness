import { useState } from 'react'
import { ChevronDown, ChevronRight } from 'lucide-react'
import { sendCommand } from '@/commands/channel'
import { loopStep, taskProgress, type LoopStep, type TaskState } from '@/events'
import { formatElapsed, formatValue } from '@/lib/labels'
import { cn } from '@/lib/utils'
import { useRun } from '@/store/hooks'
import { useMissionStore } from '@/store/mission'
import { Button } from '@/components/ui/button'
import { FOCUS_RING, HOVER_TRANSITION } from '@/components/ui/surface'
import { TaskDetails } from './TaskDetails'

const STEPS: { key: LoopStep; label: string; hint: string }[] = [
  { key: 'observe', label: 'Observe', hint: 'Watch telemetry while the command runs' },
  { key: 'verify', label: 'Verify', hint: 'Compare the observed state with the target' },
  { key: 'diagnose', label: 'Diagnose', hint: 'Work out what went wrong' },
  { key: 'correct', label: 'Correct', hint: 'Retry, adjust, or replan within the retry cap' },
]

/** How long the current wait has gone on. Mounted only while one is running, so it re-renders alone. */
function Elapsed({ since }: { since: number }) {
  const now = useMissionStore((state) => state.mission.now)
  return <span className="tabular-nums">{formatElapsed(now - since)}</span>
}

/** Four dots that rise in turn while working, or one still dot while waiting on the operator. */
function ActivityDots({ waiting = false }: { waiting?: boolean }) {
  if (waiting) {
    return (
      <span className="grid size-[18px] shrink-0 place-items-center" aria-hidden>
        <span className="size-1.5 rounded-full bg-muted-foreground" />
      </span>
    )
  }
  return (
    <span className="grid size-[18px] shrink-0 grid-cols-2 place-content-center gap-1 text-muted-foreground" aria-hidden>
      {[0, 150, 450, 300].map((delay) => (
        <span key={delay} className="thinking-dot size-1 rounded-full bg-current" style={{ animationDelay: `${delay}ms` }} />
      ))}
    </span>
  )
}

function LoopStrip({ runId }: { runId: string }) {
  const phase = useRun(runId, (run) => run.phase)
  const active = phase ? loopStep(phase) : null
  return (
    <ol className="flex items-center gap-1.5 text-xs" aria-label="Agent loop">
      {STEPS.map((step, index) => (
        <li key={step.key} className="flex items-center gap-1.5" title={step.hint}>
          {index > 0 && (
            <span className="text-muted-foreground/50" aria-hidden>
              ·
            </span>
          )}
          <span
            aria-current={active === step.key ? 'step' : undefined}
            className={cn(
              'transition-colors duration-200 ease-soft',
              active === step.key ? 'font-medium text-foreground' : 'text-muted-foreground',
            )}
          >
            {step.label}
          </span>
        </li>
      ))}
    </ol>
  )
}

/**
 * A plan that needs a person's go-ahead: fly it, or turn it down. The buttons only send the
 * request; what happens next comes from the backend. If the request is declined, the reason is shown.
 */
function ApprovePlan({ runId }: { runId: string }) {
  const planId = useRun(runId, (run) => run.plan?.id)
  const [reason, setReason] = useState<string | null>(null)
  if (!planId) return null
  const answer = async (type: 'plan.approve' | 'plan.reject') => {
    const result = await sendCommand({ type, runId, planId })
    setReason(result && !result.accepted ? (result.reason ?? 'The request was not sent.') : null)
  }
  return (
    <div className="ml-auto flex flex-wrap items-center justify-end gap-2 max-sm:w-full">
      {reason && (
        <span role="status" className="text-xs text-text-secondary max-sm:w-full">
          {reason}
        </span>
      )}
      <Button variant="secondary" aria-label="Cancel plan" className="h-9 px-4 max-sm:flex-1" onClick={() => void answer('plan.reject')}>
        Cancel
      </Button>
      <Button className="h-9 px-4 max-sm:flex-1" onClick={() => void answer('plan.approve')}>
        Approve plan
      </Button>
    </div>
  )
}

/** One finished step in the log: what it was and what was read, with its raw record a click away. */
function LogRow({ task }: { task: TaskState }) {
  const [open, setOpen] = useState(false)
  const reading =
    task.expected && task.observed !== null ? formatValue(task.expected.metric, task.observed) : null
  return (
    <li>
      <button
        type="button"
        aria-expanded={open}
        onClick={() => setOpen((value) => !value)}
        className={cn(
          'flex min-h-10 w-full items-center gap-2 px-4 text-left text-text-secondary hover:bg-accent hover:text-foreground focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring focus-visible:outline-none',
          HOVER_TRANSITION,
        )}
      >
        <span className="min-w-0 flex-1 truncate">{task.label}</span>
        {reading && <span className="shrink-0 text-xs tabular-nums text-muted-foreground">{reading}</span>}
        <ChevronRight
          className={cn(
            'size-4 shrink-0 text-muted-foreground transition-transform duration-200 ease-soft motion-reduce:transition-none',
            open && 'rotate-90',
          )}
          aria-hidden
        />
      </button>
      {open && <TaskDetails task={task} />}
    </li>
  )
}

/** Everything the run has done so far, newest last, then where it is in the loop. */
function ActivityLog({ runId }: { runId: string }) {
  const order = useRun(runId, (run) => run.taskOrder)
  const tasks = useRun(runId, (run) => run.tasks)
  const finished = (order ?? [])
    .map((id) => tasks?.[id])
    .filter((task): task is TaskState => !!task && task.finishedAt !== undefined && task.status !== 'replaced')
  return (
    <ul className="divide-y-[0.5px] divide-border border-t-[0.5px] border-border motion-safe:animate-in motion-safe:fade-in motion-safe:duration-200">
      {finished.map((task) => (
        <LogRow key={task.id} task={task} />
      ))}
      <li className="flex min-h-10 items-center px-4">
        <LoopStrip runId={runId} />
      </li>
    </ul>
  )
}

/**
 * The last row of the plan's card, or a line of its own before there is a plan: what the agent is
 * doing right now, how long it has been at it, and a chevron that opens the log of everything done
 * so far. It is the one place that says "Planning", "Replanning" or the step in motion. A plan that
 * needs approval gets its two buttons here, on the plan itself.
 */
export function RunStatus({ runId }: { runId: string }) {
  const [open, setOpen] = useState(false)
  const phase = useRun(runId, (run) => run.phase)
  const thinking = useRun(runId, (run) => run.thinking)
  const current = useRun(runId, (run) => (run.currentTaskId ? run.tasks[run.currentTaskId] : undefined))
  const position = useRun(runId, (run) => {
    const at = taskProgress(run)
    return at && `${at.index} of ${at.total}`
  })
  const startedAt = useRun(runId, (run) => run.startedAt)
  const asked = useRun(runId, (run) => run.questions.at(-1)?.askedAt)
  const holding = useRun(runId, (run) => run.telemetry.at(-1)?.flightState === 'hovering')
  const hasPlan = useRun(runId, (run) => run.taskOrder.length > 0) ?? false
  const hasLog = useRun(runId, (run) => run.taskOrder.some((id) => run.tasks[id]?.finishedAt !== undefined)) ?? false
  if (!phase || phase === 'finished') return null
  const approving = phase === 'awaiting_approval' && !thinking

  // The step's name is already in the list, turning; here it is how far along the plan is.
  const step = position ? `step ${position}` : undefined
  let text: string
  let since: number | undefined
  if (thinking) {
    text = thinking.purpose === 'plan' ? 'Planning' : holding ? 'Replanning, holding position' : 'Replanning'
    since = thinking.since
  } else if (phase === 'planning') {
    text = 'Planning'
    since = startedAt
  } else if (phase === 'awaiting_reply') {
    text = 'Waiting for your answer'
    since = asked
  } else if (phase === 'awaiting_approval') {
    text = 'Waiting for your approval'
  } else if (phase === 'verifying') {
    text = step ? `Checking ${step}` : 'Checking'
    since = current?.startedAt
  } else if (phase === 'diagnosing') {
    text = 'Working out what went wrong'
    since = current?.finishedAt ?? current?.startedAt
  } else if (phase === 'correcting') {
    text = 'Choosing a correction'
    since = current?.finishedAt ?? current?.startedAt
  } else {
    text = position ? `Step ${position}` : 'Working'
    since = current?.startedAt ?? startedAt
  }

  return (
    // In the card its dots line up with the step icons; before there is a plan it sits at the left edge.
    <div className={cn(hasPlan && 'border-t-[0.5px] border-border')}>
      {/* On a phone the approval buttons go under the words rather than cutting them short. */}
      <div
        className={cn(
          'flex items-center gap-x-3 gap-y-2',
          hasPlan && 'min-h-12 px-4 py-1.5',
          // The buttons sit as far from the lines above and below as the steps do (12 px).
          phase === 'awaiting_approval' && cn('flex-wrap', hasPlan && 'py-3'),
        )}
      >
        <ActivityDots waiting={approving || (!thinking && phase === 'awaiting_reply')} />
        {/* Nothing to open until a step has finished, so there is no chevron to promise one. */}
        <button
          type="button"
          aria-expanded={hasLog ? open : undefined}
          disabled={!hasLog}
          onClick={() => setOpen((value) => !value)}
          className={cn(
            'flex min-w-0 items-center gap-1.5 rounded-row text-left enabled:hover:text-foreground',
            // Waiting on you is the one status that asks for something, so it is the one in full strength.
            approving ? 'font-medium text-foreground' : 'text-text-secondary',
            HOVER_TRANSITION,
            FOCUS_RING,
          )}
        >
          <span role="status" className="truncate">
            {text}
          </span>
          {since !== undefined && (
            <span className="shrink-0 text-muted-foreground">
              <Elapsed since={since} />
            </span>
          )}
          {hasLog && (
            <ChevronDown
              className={cn(
                'size-4 shrink-0 text-muted-foreground transition-transform duration-200 ease-soft motion-reduce:transition-none',
                open && 'rotate-180',
              )}
              aria-hidden
            />
          )}
        </button>
        {phase === 'awaiting_approval' && <ApprovePlan runId={runId} />}
      </div>
      {open && hasLog && <ActivityLog runId={runId} />}
    </div>
  )
}
