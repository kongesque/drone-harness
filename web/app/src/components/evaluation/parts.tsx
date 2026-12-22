import { Fragment, useEffect, useState, type ReactNode } from 'react'
import { ChevronRight } from 'lucide-react'
import { RadioGroup } from 'radix-ui'
import { Button } from '@/components/ui/button'
import { FOCUS_RING, HOVER_TRANSITION } from '@/components/ui/surface'
import { percent } from '@/lib/evaluation'
import { cn } from '@/lib/utils'

/** The Evaluation page's own pieces, in the Settings look: small grey labels over grouped cards. */

export function StatusDot({ tone }: { tone: 'warn' | 'danger' }) {
  return <span className={cn('size-1.5 shrink-0 rounded-full', tone === 'danger' ? 'bg-danger' : 'bg-warn')} aria-hidden />
}

export function Notice({ tone, children }: { tone: 'warn' | 'danger'; children: ReactNode }) {
  return (
    <p role="status" className={cn('flex items-center gap-2 px-1 text-xs', tone === 'danger' ? 'text-danger' : 'text-warn')}>
      <StatusDot tone={tone} />
      <span>{children}</span>
    </p>
  )
}

export function Group({ label, aside, note, children }: { label: string; aside?: ReactNode; note?: ReactNode; children: ReactNode }) {
  return (
    <section className="space-y-2">
      {aside ? (
        <div className="flex items-center justify-between gap-4 px-1">
          <h2 className="shrink-0 text-xs text-muted-foreground">{label}</h2>
          {aside}
        </div>
      ) : (
        <h2 className="px-1 text-xs text-muted-foreground">{label}</h2>
      )}
      <div className="divide-y-[0.5px] divide-border overflow-hidden rounded-dialog bg-card">{children}</div>
      {note && <div className="px-1 text-xs text-muted-foreground">{note}</div>}
    </section>
  )
}

export function Row({ label, children }: { label: ReactNode; children: ReactNode }) {
  return (
    <div className="flex min-h-12 items-center justify-between gap-4 px-4 py-2">
      <span className="min-w-0">{label}</span>
      <span className="shrink-0 text-right text-text-secondary tabular-nums">{children}</span>
    </div>
  )
}

/**
 * Count in quiet grey on the left, percentage aligned in a fixed right column so rows scan straight
 * down. With `countOnly` there is no percentage: too few flights for one.
 */
export function ScoreValue({
  passed,
  total,
  primary,
  countOnly,
}: {
  passed: number
  total: number
  primary?: boolean
  countOnly?: boolean
}) {
  if (total <= 0) return <span className="text-muted-foreground">–</span>
  if (countOnly) {
    return (
      <span className={cn('text-foreground tabular-nums', primary && 'text-lg font-medium')}>
        {passed} / {total}
      </span>
    )
  }
  return (
    <span className="inline-flex items-baseline gap-3 tabular-nums">
      <span className="text-xs text-muted-foreground">
        {passed} / {total}
      </span>
      <span className={cn('w-14 text-right text-foreground', primary && 'text-lg font-medium')}>
        {percent(passed, total)}
      </span>
    </span>
  )
}

export function Chevron({ open }: { open?: boolean }) {
  return (
    <ChevronRight
      className={cn(
        'size-4 shrink-0 text-muted-foreground/70 transition-[transform,color] duration-200 ease-soft group-hover:text-foreground',
        open && 'rotate-90 text-muted-foreground',
      )}
      aria-hidden
    />
  )
}

export function Skeleton() {
  return (
    <div className="appear-late space-y-2" aria-hidden>
      <div className="h-[1.125rem]" />
      <div className="divide-y-[0.5px] divide-border overflow-hidden rounded-dialog bg-card">
        {['w-1/3', 'w-1/2', 'w-2/5'].map((width) => (
          <div key={width} className="flex h-14 items-center px-4">
            <div className={cn('h-3.5 rounded-full bg-muted motion-safe:animate-pulse', width)} />
          </div>
        ))}
      </div>
    </div>
  )
}

/**
 * Stopping or deleting a run cannot be undone, so it takes a second click. `act` resolves with
 * the reason when the server declines.
 */
export function ConfirmButton({
  label,
  confirm,
  act,
  onDeclined,
}: {
  label: string
  confirm: string
  act: () => Promise<string | null>
  onDeclined: (reason: string | null) => void
}) {
  const [confirming, setConfirming] = useState(false)
  const [busy, setBusy] = useState(false)
  useEffect(() => {
    if (!confirming) return
    const timer = setTimeout(() => setConfirming(false), 3000)
    return () => clearTimeout(timer)
  }, [confirming])
  const click = async () => {
    if (busy) return
    if (!confirming) {
      onDeclined(null)
      setConfirming(true)
      return
    }
    setConfirming(false)
    setBusy(true)
    try {
      onDeclined(await act())
    } finally {
      setBusy(false)
    }
  }
  return (
    <Button
      variant={confirming ? 'danger' : 'secondary'}
      disabled={busy}
      className={cn('font-normal', !confirming && 'text-danger')}
      onKeyDown={(event) => {
        if (confirming && event.key === 'Escape') {
          event.preventDefault()
          setConfirming(false)
        }
      }}
      onClick={() => void click()}
    >
      {confirming ? confirm : label}
    </Button>
  )
}

export function Declined({ reason }: { reason: string | null }) {
  if (!reason) return null
  return (
    <span role="status" className="inline-flex items-center gap-2 text-warn">
      <StatusDot tone="warn" />
      <span>{reason}</span>
    </span>
  )
}

/** Wraps a delimited identifier (DSL `;` or scenario `_`) at its delimiters without altering copied text. */
export function BreakableText({ text, delimiter }: { text: string; delimiter: string }) {
  const parts = text.split(delimiter)
  return parts.map((part, index) => (
    <Fragment key={index}>
      {part}
      {index < parts.length - 1 && (
        <>
          {delimiter}
          <wbr />
        </>
      )}
    </Fragment>
  ))
}

/** A plan, or a command to type. */
export function Code({ text, delimiter }: { text: string; delimiter: string }) {
  return (
    <code className="block rounded-inset bg-muted px-2.5 py-1.5 font-mono text-xs leading-5 wrap-anywhere text-foreground">
      <BreakableText text={text} delimiter={delimiter} />
    </code>
  )
}

/** A small choice between a few options; arrow keys move between them. */
export function Choices<T extends string>({
  label,
  value,
  onChange,
  options,
}: {
  label: string
  value: T
  onChange: (value: T) => void
  options: readonly { value: T; label: string; count?: number }[]
}) {
  return (
    <RadioGroup.Root
      value={value}
      onValueChange={(next) => onChange(next as T)}
      aria-label={label}
      orientation="horizontal"
      className="inline-flex rounded-row bg-muted p-0.5"
    >
      {options.map((option) => (
        <RadioGroup.Item
          key={option.value}
          value={option.value}
          className={cn(
            'inline-flex h-6 items-center gap-1.5 rounded-[8px] px-2.5 text-xs tabular-nums outline-none',
            HOVER_TRANSITION,
            FOCUS_RING,
            'text-muted-foreground hover:text-foreground data-[state=checked]:bg-card data-[state=checked]:text-foreground',
          )}
        >
          <span>{option.label}</span>
          {option.count !== undefined && <span className="text-muted-foreground">{option.count}</span>}
        </RadioGroup.Item>
      ))}
    </RadioGroup.Root>
  )
}
