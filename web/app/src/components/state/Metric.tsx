import { cn } from '@/lib/utils'

export type MetricTone = 'neutral' | 'warn' | 'danger'

const TONE: Record<MetricTone, string> = {
  neutral: 'text-muted-foreground',
  warn: 'text-warn',
  danger: 'text-danger',
}

/**
 * One reading as a line of a list: the label at the left, the value at the right, a hairline
 * above every line but the first. A reading with a limit shows it after the value ("150 / 250 cm").
 * When the value needs attention the label says why in words ("Altitude · near limit"), so color
 * is never the only signal.
 */
export function Metric({
  label,
  value,
  limit,
  note,
  tone = 'neutral',
}: {
  label: string
  value: string
  /** The limit this reading is held to, with its unit. */
  limit?: string
  /** A word that explains a warn or danger tone. */
  note?: string
  tone?: MetricTone
}) {
  return (
    <div className="flex h-9 items-center justify-between gap-4 border-t-[0.5px] border-border first:border-t-0">
      <dt className="text-muted-foreground">
        {label}
        {note && <span className={TONE[tone]}> · {note}</span>}
      </dt>
      <dd className={cn('tabular-nums', tone !== 'neutral' && TONE[tone])}>
        {value}
        {limit && <span className={tone === 'neutral' ? 'text-muted-foreground' : undefined}> / {limit}</span>}
      </dd>
    </div>
  )
}
