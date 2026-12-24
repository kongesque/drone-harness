import type { ReactNode } from 'react'
import { cn } from '@/lib/utils'
import { CORRECTION_LABEL, FAILURE_LABEL, SAFETY_RULE_LABEL } from '@/lib/labels'
import { useRun } from '@/store/hooks'
import { useEntrance } from './entrance'
import { TASK_INDENT } from './taskIndent'

/**
 * What went wrong at a step and what was done about it, under that step: the safety layer's
 * verdict, the diagnosis, and the correction that followed. Together they are the visible Observe,
 * Verify, Diagnose, Correct loop. They are quiet, plain sentences: the numbers that matter are in
 * the step's own row, in the one color on the page.
 */

interface TaskProps {
  runId: string
  taskId: string
}

const body = 'leading-6 text-text-secondary'

function Callout({ title, children }: { title: ReactNode; children?: ReactNode }) {
  const entrance = useEntrance('motion-safe:animate-in motion-safe:fade-in motion-safe:duration-200')
  return (
    <div className={cn(TASK_INDENT, entrance)}>
      <p className={body}>{title}</p>
      {children}
    </div>
  )
}

const meta = 'text-muted-foreground'

export function SafetyCallout({ runId, taskId }: TaskProps) {
  const safety = useRun(runId, (run) => run.tasks[taskId]?.safety)
  if (safety?.verdict !== 'rejected') return null
  return (
    <Callout
      title={
        <>
          <span className="text-foreground">Blocked by safety</span>
          {safety.rule && <span className={meta}> · {SAFETY_RULE_LABEL[safety.rule]}</span>}
        </>
      }
    >
      {safety.message && <p className={body}>{safety.message}</p>}
      <p className="text-xs text-muted-foreground">No command was sent.</p>
    </Callout>
  )
}

export function DiagnosisCallout({ runId, taskId }: TaskProps) {
  const diagnosis = useRun(runId, (run) => run.tasks[taskId]?.diagnosis)
  // A safety rejection already shows its own note.
  if (!diagnosis || diagnosis.failure === 'rejected') return null

  return (
    <Callout
      title={
        <>
          <span className="text-foreground">{FAILURE_LABEL[diagnosis.failure]}.</span> {diagnosis.summary}
        </>
      }
    />
  )
}

export function CorrectionCallout({ runId, taskId }: TaskProps) {
  const correction = useRun(runId, (run) => run.tasks[taskId]?.correction)
  const retryCap = useRun(runId, (run) => run.retryCap)
  // When the agent has already said it in its own words, repeating the reason is noise. So is the new
  // plan's DSL, which the server sends as the reason: the new steps are listed right below.
  const agentSaidIt = useRun(runId, (run) =>
    run.notes?.some((note) => note.afterTaskId === taskId && note.from === 'agent'),
  )
  if (!correction) return null
  const reason = agentSaidIt || correction.rationale?.startsWith('New plan for the rest: ') ? undefined : correction.rationale

  return (
    <Callout
      title={
        <>
          {CORRECTION_LABEL[correction.kind]}
          <span className={meta}>
            {' '}
            · {correction.source === 'llm' ? `LLM · ${correction.attempt}${retryCap ? ` of ${retryCap}` : ''}` : 'Rule'}
          </span>
        </>
      }
    >
      {reason && <p className={body}>{reason}</p>}
    </Callout>
  )
}

/** Short notes the agent wrote after a task, and any steering messages from the user. */
export function RunNotes({ runId, taskId }: TaskProps) {
  const notes = useRun(runId, (run) => run.notes)
  const mine = notes?.filter((note) => note.afterTaskId === taskId)
  if (!mine || mine.length === 0) return null
  return (
    <div className={cn(TASK_INDENT, 'space-y-1')}>
      {mine.map((note) => (
        <p key={note.t + note.text} className={body}>
          {note.from === 'user' && <span className="text-muted-foreground">You </span>}
          {note.text}
        </p>
      ))}
    </div>
  )
}
