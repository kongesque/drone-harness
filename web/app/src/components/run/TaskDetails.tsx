import type { ReactNode } from 'react'
import type { TaskState } from '@/events'
import { SAFETY_RULE_LABEL, describeAction, formatMs, formatSigned, formatValue } from '@/lib/labels'

function DetailRow({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="contents">
      <dt className="text-muted-foreground">{label}</dt>
      <dd className="min-w-0 text-text-secondary">{children}</dd>
    </div>
  )
}

/** Everything the backend recorded for a task. Collapsed by default (progressive disclosure). */
export function TaskDetails({ task }: { task: TaskState }) {
  const { expected } = task
  return (
    <dl className="grid grid-cols-[5.5rem_1fr] gap-x-3 gap-y-1.5 px-3 pt-1 pb-3 text-xs leading-5">
      <DetailRow label="Action">{describeAction(task.action)}</DetailRow>
      {task.rationale && <DetailRow label="Why">{task.rationale}</DetailRow>}
      {task.safety && (
        <DetailRow label="Safety">
          {task.safety.verdict === 'allowed' ? 'Allowed' : 'Rejected'}
          {task.safety.rule && ` · ${SAFETY_RULE_LABEL[task.safety.rule]}`}
        </DetailRow>
      )}
      {expected && (
        <DetailRow label="Expected">
          <span className="tabular-nums">
            {formatValue(expected.metric, expected.target)} ± {formatValue(expected.metric, expected.tolerance)}
          </span>
        </DetailRow>
      )}
      {task.observed !== null && expected && (
        <DetailRow label="Observed">
          <span className="tabular-nums">
            {formatValue(expected.metric, task.observed)}
            {task.residual !== null && task.residual !== 0 && (
              <> · remaining {formatSigned(expected.metric, task.residual)}</>
            )}
          </span>
        </DetailRow>
      )}
      {!task.verifiable && <DetailRow label="Verification">Basic telemetry cannot confirm this action.</DetailRow>}
      {task.commands.length > 0 && (
        <DetailRow label="Commands">
          <ul className="space-y-0.5">
            {task.commands.map((command) => (
              <li key={command.id} className="flex gap-2 tabular-nums">
                <code className="font-mono text-foreground">{command.raw}</code>
                <span className="text-muted-foreground">
                  {command.outcome ?? 'sent'}
                  {command.latencyMs !== undefined && ` · ${formatMs(command.latencyMs)}`}
                </span>
              </li>
            ))}
          </ul>
        </DetailRow>
      )}
      {task.faults.length > 0 && (
        <DetailRow label="Injected">
          <span className="text-warn">{task.faults.join('; ')}</span>
        </DetailRow>
      )}
    </dl>
  )
}
