import { Check, CircleCheck, CircleDashed, Minus, ShieldAlert, TriangleAlert } from 'lucide-react'
import type { TaskStatus } from '@/events'
import { cn } from '@/lib/utils'

/** A faint ring with a brighter arc that turns: a step that is under way. */
function Spinner({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 18 18" fill="none" className={cn('size-[18px] shrink-0 motion-safe:animate-spin', className)} aria-hidden>
      <circle cx="9" cy="9" r="7.25" className="stroke-border-strong" strokeWidth="1.75" />
      <path d="M9 1.75a7.25 7.25 0 0 1 7.25 7.25" className="stroke-foreground" strokeWidth="1.75" strokeLinecap="round" />
    </svg>
  )
}

/** A filled grey tick: done, passed. Grey on purpose, since "fine" is the absence of colour here. */
export function DoneTick({ className }: { className?: string }) {
  return (
    <span className={cn('grid size-[18px] shrink-0 place-items-center rounded-full bg-muted-foreground text-background', className)} aria-hidden>
      <Check className="size-[65%]" strokeWidth={3} />
    </span>
  )
}

/**
 * One icon per task status, all on the same 18 px circle: dashed for a step that has not started,
 * a turning ring for one under way, a filled tick when it is done and verified, an outlined tick
 * when it is done but could not be verified. Each also has a label or a reading next to it
 * where it matters, so state is never carried by color alone.
 */
export function StatusIcon({ status, className }: { status: TaskStatus; className?: string }) {
  const base = cn('size-[18px] shrink-0', className)
  switch (status) {
    case 'pending':
      return <CircleDashed className={cn(base, 'text-muted-foreground')} strokeWidth={1.5} aria-hidden />
    case 'running':
    case 'verifying':
      return <Spinner className={className} />
    case 'verified':
      return <DoneTick className={className} />
    case 'unverified':
      // Done, but nothing could confirm it: the verified tick's circle, outlined instead of filled.
      return <CircleCheck className={cn(base, 'text-muted-foreground')} strokeWidth={1.5} aria-hidden />
    case 'deviated':
      return <TriangleAlert className={cn(base, 'text-warn')} aria-hidden />
    case 'blocked':
      return <ShieldAlert className={cn(base, 'text-safety')} aria-hidden />
    case 'replaced':
    case 'skipped':
    case 'stopped':
      return <Minus className={cn(base, 'text-muted-foreground')} aria-hidden />
  }
}
