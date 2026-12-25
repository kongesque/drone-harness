import type { ReactNode } from 'react'
import { cn } from '@/lib/utils'

/** A faint line between the rows of a card, as wide as their text. */
export const ROWS =
  "[&>*+*]:relative [&>*+*]:before:pointer-events-none [&>*+*]:before:absolute [&>*+*]:before:inset-x-4 [&>*+*]:before:top-0 [&>*+*]:before:h-[0.5px] [&>*+*]:before:bg-border [&>*+*]:before:content-['']"

/** A card of rows under a small heading, with an optional note below. */
export function Group({ label, note, children }: { label: string; note?: ReactNode; children: ReactNode }) {
  return (
    <section className="space-y-2">
      <h3 className="px-4 text-xs text-muted-foreground">{label}</h3>
      <div className={cn('overflow-hidden rounded-dialog bg-card', ROWS)}>{children}</div>
      {note && <p className="px-4 text-xs text-muted-foreground">{note}</p>}
    </section>
  )
}

export function Row({ label, children }: { label: ReactNode; children: ReactNode }) {
  return (
    <div className="flex min-h-12 items-center justify-between gap-6 px-4 py-2">
      <span className="min-w-0">{label}</span>
      <span className="text-text-secondary tabular-nums">{children}</span>
    </div>
  )
}
