import { cn } from '@/lib/utils'

/** A grey bar that pulses (still, when the person prefers less motion). */
function Bar({ className }: { className: string }) {
  return <div className={cn('rounded-md bg-muted motion-safe:animate-pulse', className)} aria-hidden />
}

/**
 * What the conversation looks like while a saved mission loads: the shape of a run, not a message.
 * Your instruction on the right, then a run card with a heading, a few task rows, and a report.
 */
export function ChatSkeleton() {
  return (
    <div role="status" aria-busy="true" aria-label="Loading mission" className="flex flex-col gap-4">
      <div className="ml-auto h-11 w-[55%] rounded-composer bg-card motion-safe:animate-pulse" aria-hidden />
      <div className="space-y-4">
        <Bar className="h-3 w-24" />
        <Bar className="h-4 w-2/3" />
        <div className="space-y-3 pl-1">
          {['w-3/5', 'w-1/2', 'w-2/3', 'w-2/5'].map((label) => (
            <div key={label} className="flex items-center gap-3">
              <div className="size-[18px] shrink-0 rounded-full bg-muted motion-safe:animate-pulse" aria-hidden />
              <Bar className={cn('h-3.5', label)} />
              <Bar className="ml-auto h-3 w-12" />
            </div>
          ))}
        </div>
        <Bar className="h-3 w-40" />
        <Bar className="h-3 w-3/4" />
      </div>
      <span className="sr-only">Loading mission…</span>
    </div>
  )
}

/** The message box's place while loading: a bar the size of the real one. */
export function ComposerSkeleton() {
  return <div className="h-[49px] rounded-composer bg-card motion-safe:animate-pulse" aria-hidden />
}
