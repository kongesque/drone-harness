import type { ComponentProps, ReactNode } from 'react'
import { Switch } from '@/components/ui/switch'

/** A settings card: a soft fill, with the rows held together by space alone. */
export const CARD = 'overflow-hidden rounded-dialog bg-card/60 py-1'

/** A row's action, as plain text that ends where the row does. It gets its fill when pointed at. */
export const ROW_ACTION = 'relative left-3 font-normal'

/** A card of rows under a small heading, with an optional note below. */
export function Group({ label, note, children }: { label: string; note?: ReactNode; children: ReactNode }) {
  return (
    <section className="space-y-2">
      <h3 className="px-4 text-xs text-muted-foreground">{label}</h3>
      <div className={CARD}>{children}</div>
      {note && <p className="px-4 text-xs text-muted-foreground">{note}</p>}
    </section>
  )
}

export function Row({ label, children }: { label: ReactNode; children: ReactNode }) {
  return (
    <div className="flex min-h-11 items-center justify-between gap-6 px-4 py-1.5">
      <span className="min-w-0">{label}</span>
      <span className="text-text-secondary tabular-nums">{children}</span>
    </div>
  )
}

/** A switch that is on is a soft grey here, not the page's brightest spot. */
export function QuietSwitch(props: ComponentProps<typeof Switch>) {
  return <Switch className="data-checked:bg-text-secondary" {...props} />
}
