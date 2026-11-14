import { ArrowDown } from 'lucide-react'
import { useStickToBottom } from '@/hooks/useStickToBottom'
import { useRun } from '@/store/hooks'
import { useMissionStore } from '@/store/mission'
import { RunCard } from './RunCard'

function UserMessage({ runId }: { runId: string }) {
  const instruction = useRun(runId, (run) => run.instruction)
  if (!instruction) return null
  return (
    <div className="ml-auto max-w-[85%] rounded-composer bg-card px-4 py-2.5 leading-6 motion-safe:animate-in motion-safe:fade-in motion-safe:slide-in-from-bottom-1 motion-safe:duration-200">
      {instruction}
    </div>
  )
}

function EmptyThread() {
  return (
    <div className="grid h-[40vh] place-items-center text-center">
      <p className="text-text-secondary">No run yet</p>
    </div>
  )
}

/**
 * The conversation: each run is the user's instruction followed by a Run card. The view
 * follows new content like a chat, and offers a jump-to-latest button if you scroll up.
 */
export function RunThread() {
  const runIds = useMissionStore((state) => state.mission.runOrder)
  const { scrollRef, contentRef, atBottom, scrollToBottom } = useStickToBottom()

  return (
    <div className="relative min-h-0 w-full flex-1">
      {/* The scrollbar gutter is reserved on both sides, so the column sits at the same place, centered
            under the replay bar and over the message box, whether or not the thread is tall enough to scroll. */}
      <div ref={scrollRef} className="scrollbar-quiet h-full overflow-y-auto [scrollbar-gutter:stable_both-edges]">
        <div ref={contentRef} className="@container mx-auto flex w-full max-w-[760px] flex-col gap-8 px-4 pt-4 pb-8 sm:px-6">
          {runIds.length === 0 ? (
            <EmptyThread />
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
        <button
          type="button"
          onClick={scrollToBottom}
          className="absolute bottom-4 left-1/2 flex -translate-x-1/2 items-center gap-1.5 rounded-full border-[0.5px] border-border-strong bg-card px-3 py-1.5 text-xs text-text-secondary shadow-lg transition-colors duration-[120ms] ease-out hover:text-foreground motion-safe:animate-in motion-safe:fade-in"
        >
          <ArrowDown className="size-3.5" aria-hidden />
          Jump to latest
        </button>
      )}
    </div>
  )
}
