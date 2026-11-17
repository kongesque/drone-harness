import { useMemo, useState } from 'react'
import { Circle, CircleX, LoaderCircle } from 'lucide-react'
import { DoneTick } from '@/components/run/StatusIcon'
import { sendCommand } from '@/commands/channel'
import { preflightRows, summarizePreflight, type RowState } from '@/lib/preflight'
import { cn } from '@/lib/utils'
import { useMissionStore } from '@/store/mission'

function RowIcon({ state }: { state: RowState }) {
  switch (state) {
    case 'pass':
      return <DoneTick />
    case 'fail':
      return <CircleX className="size-[18px] shrink-0 text-danger" aria-hidden />
    case 'pending':
      return <LoaderCircle className="size-[18px] shrink-0 text-text-secondary motion-safe:animate-spin" aria-hidden />
    case 'waiting':
      return <Circle className="size-[18px] shrink-0 text-muted-foreground" aria-hidden />
  }
}

const STATE_WORD: Record<RowState, string> = {
  pass: 'passed',
  fail: 'failed',
  pending: 'checking',
  waiting: 'waiting',
}

/**
 * The eight pre-flight checks, as the backend reports them. The UI never decides that a check
 * passed. The one thing a person does here is confirm the flight area is clear, and that button
 * stays off until every automatic check has passed.
 */
export function PreflightChecklist() {
  const preflight = useMissionStore((state) => state.mission.preflight)
  const rows = useMemo(() => preflightRows(preflight), [preflight])
  const summary = summarizePreflight(rows)
  const [declined, setDeclined] = useState<string | null>(null)

  const confirmArea = async () => {
    const result = await sendCommand({ type: 'preflight.confirm', check: 'area_clear' })
    setDeclined(result && !result.accepted ? (result.reason ?? 'Not confirmed.') : null)
  }

  return (
    <section aria-labelledby="preflight-heading" className="space-y-2">
      <div className="flex items-baseline justify-between px-1">
        <h2 id="preflight-heading" className="font-medium">
          Pre-flight checks
        </h2>
        <p aria-live="polite" className={cn('text-xs tabular-nums', summary.failed > 0 ? 'text-danger' : 'text-muted-foreground')}>
          {summary.failed > 0 ? `${summary.failed} failed` : `${summary.passed} of ${summary.total} passed`}
        </p>
      </div>

      <ul className="divide-y-[0.5px] divide-border overflow-hidden rounded-dialog border-[0.5px] border-border bg-card">
        {rows.map((row) => (
          <li key={row.id} className="flex min-h-11 items-center gap-3 px-4 py-2">
            <RowIcon state={row.state} />
            <span className="flex-1">
              {row.label}
              <span className="sr-only"> ({STATE_WORD[row.state]})</span>
            </span>
            {row.human && row.state !== 'pass' ? (
              <button
                type="button"
                onClick={() => void confirmArea()}
                disabled={!summary.canConfirm}
                className="h-8 rounded-row bg-primary px-3 text-sm font-medium text-primary-foreground transition-opacity duration-[120ms] ease-out hover:opacity-90 focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none disabled:pointer-events-none disabled:bg-muted disabled:text-muted-foreground"
              >
                Confirm area is clear
              </button>
            ) : (
              <span className={cn('text-xs tabular-nums', row.state === 'fail' ? 'text-danger' : 'text-text-secondary')}>
                {row.detail}
              </span>
            )}
          </li>
        ))}
      </ul>

      {declined && (
        <p role="status" className="px-1 text-xs text-text-secondary">
          {declined}
        </p>
      )}
    </section>
  )
}
