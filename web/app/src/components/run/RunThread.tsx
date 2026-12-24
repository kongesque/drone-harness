import { useEffect, useState } from 'react'
import { ArrowDown } from 'lucide-react'
import { FOCUS_RING, HOVER_TRANSITION } from '@/components/ui/surface'
import { useStickToBottom } from '@/hooks/useStickToBottom'
import { useRun } from '@/store/hooks'
import { useVisibleRunIds } from '@/store/live'
import { ChatLoading } from './ChatLoading'
import { EntranceProvider, useEntrance } from './entrance'
import { cn } from '@/lib/utils'
import { RunCard } from './RunCard'

function UserMessage({ runId }: { runId: string }) {
  const instruction = useRun(runId, (run) => run.instruction)
  const entrance = useEntrance('motion-safe:animate-in motion-safe:fade-in motion-safe:slide-in-from-bottom-1 motion-safe:duration-200')
  if (!instruction) return null
  return (
    <div className={cn('ml-auto max-w-[85%] rounded-composer bg-card px-4 py-2.5 leading-6', entrance)}>
      {instruction}
    </div>
  )
}

/**
 * The conversation: each run is the user's instruction followed by a Run card. The view
 * follows new content like a chat, and offers a jump-to-latest button if you scroll up.
 */
export function RunThread() {
  const runIds = useVisibleRunIds()
  const { scrollRef, contentRef, atBottom, scrollToBottom } = useStickToBottom()
  // What is here on the first frame is the mission as it was saved: it is shown, not animated in.
  const [settled, setSettled] = useState(false)
  useEffect(() => {
    const frame = requestAnimationFrame(() => setSettled(true))
    return () => cancelAnimationFrame(frame)
  }, [])

  return (
    <EntranceProvider value={settled}>
      <div className="relative min-h-0 w-full flex-1">
        {/* The scrollbar gutter is reserved on both sides, so the column sits at the same place, centered
              under the replay bar and over the message box, whether or not the thread is tall enough to scroll. */}
        <div ref={scrollRef} className="scrollbar-quiet h-full overflow-y-auto min-[1100px]:[scrollbar-gutter:stable_both-edges]">
          <div ref={contentRef} className={cn('@container mx-auto flex w-full max-w-[760px] flex-col gap-8 px-4 pt-4 pb-8 sm:px-6', runIds.length === 0 && 'h-full')}>
            {runIds.length === 0 ? (
              <ChatLoading />
            ) : (
              runIds.map((runId, index) => (
                <div key={runId} className="flex flex-col gap-4">
                  <UserMessage runId={runId} />
                  <RunCard runId={runId} number={index + 1} />
                </div>
              ))
            )}
          </div>
        </div>

        {!atBottom && (
          // Just the arrow, in a 40 px circle: what it does is plain from where it sits.
          <button
            type="button"
            onClick={scrollToBottom}
            aria-label="Jump to latest"
            title="Jump to latest"
            className={cn(
              'absolute bottom-4 left-1/2 grid size-10 -translate-x-1/2 place-items-center rounded-full border-[0.5px] border-border-strong bg-background text-foreground shadow-lg hover:bg-accent motion-safe:animate-in motion-safe:fade-in',
              HOVER_TRANSITION,
              FOCUS_RING,
            )}
          >
            <ArrowDown className="size-5" aria-hidden />
          </button>
        )}
      </div>
    </EntranceProvider>
  )
}
