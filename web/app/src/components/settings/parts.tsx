import type { ReactNode } from 'react'

/** A card of rows under a small heading, with an optional action beside it and a note below. */
export function Group({ label, action, note, children }: { label: string; action?: ReactNode; note?: ReactNode; children: ReactNode }) {
  return (
    <section className="space-y-2">
      <div className="flex items-center justify-between gap-3 px-4">
        <h3 className="min-w-0 truncate text-xs text-muted-foreground">{label}</h3>
        {action}
      </div>
      <div className="divide-y-[0.5px] divide-border overflow-hidden rounded-dialog bg-card">{children}</div>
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
