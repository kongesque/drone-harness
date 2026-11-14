import { cn } from '@/lib/utils'

export type MetricTone = 'neutral' | 'warn' | 'danger'

const TONE: Record<MetricTone, string> = {
  neutral: 'text-muted-foreground',
  warn: 'text-warn',
  danger: 'text-danger',
}

/**
 * One live number with its label, as plain text with no box around it. When the value needs
 * attention the label says why in words ("Battery · low"), so color is never the only signal.
 */
export function Metric({
  label,
  value,
  note,
  tone = 'neutral',
}: {
  label: string
  value: string
  /** A word that explains a warn or danger tone. */
  note?: string
  tone?: MetricTone
}) {
  return (
    <div>
      <p className="text-xs text-muted-foreground">
        {label}
        {note && <span className={TONE[tone]}> · {note}</span>}
      </p>
      <p className={cn('mt-0.5 text-lg font-medium tabular-nums', tone !== 'neutral' && TONE[tone])}>
        {value}
      </p>
    </div>
  )
}
