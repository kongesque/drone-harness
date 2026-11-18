import { useEffect, useState } from 'react'
import { Pencil } from 'lucide-react'
import { sendCommand } from '@/commands/channel'
import { selectOpenQuestion } from '@/events'
import { FOCUS_RING, HOVER_TRANSITION } from '@/components/ui/surface'
import { Button } from '@/components/ui/button'
import { cn } from '@/lib/utils'
import { useRun } from '@/store/hooks'

/** The message box's id: "Something else" moves the cursor there. */
export const MESSAGE_BOX_ID = 'message-box'

/** The number on an option's left: the key that picks it. */
function Key({ children }: { children: React.ReactNode }) {
  return (
    <span className="grid size-8 shrink-0 place-items-center rounded-row bg-muted text-sm text-text-secondary tabular-nums">
      {children}
    </span>
  )
}

const ROW = cn(
  'flex min-h-12 w-full items-center gap-3 rounded-row px-1 text-left',
  HOVER_TRANSITION,
  FOCUS_RING,
)

/**
 * The agent's question, docked over the message box while the run waits for the answer. The
 * planner asked because it could not plan the request as given (too high, too far, a compass
 * direction), so the run is paused and nothing flies. The suggested answers are one click or one
 * key (1 to 4) each; anything else is typed in the message box under the card. Skip gives up:
 * the run ends and nothing flies. Like every control here it only sends a request. If the server
 * declines (the question timed out, say) the reason is shown.
 */
export function QuestionCard({ runId }: { runId: string }) {
  const question = useRun(runId, selectOpenQuestion)
  const [sending, setSending] = useState(false)
  const [reason, setReason] = useState<string | null>(null)
  const questionId = question?.id
  const options = question?.options

  // A new question starts clean.
  useEffect(() => {
    setSending(false)
    setReason(null)
  }, [questionId])

  const send = async (request: Parameters<typeof sendCommand>[0]) => {
    if (sending) return
    setSending(true)
    const result = await sendCommand(request)
    setSending(false)
    setReason(result && !result.accepted ? (result.reason ?? 'The request was not sent.') : null)
  }
  const answer = (text: string) => void send({ type: 'user.message', runId, text })

  // 1 to 4 pick a suggestion, unless you are typing somewhere.
  useEffect(() => {
    if (!options || options.length === 0) return
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.metaKey || event.ctrlKey || event.altKey || event.isComposing) return
      const target = event.target as HTMLElement | null
      if (target?.closest('input, textarea, select, [contenteditable="true"]')) return
      const option = options[Number(event.key) - 1]
      if (!option) return
      event.preventDefault()
      void send({ type: 'user.message', runId, text: option })
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
    // `send` only reads `sending`, which the guard inside it checks fresh on each call.
    // oxlint-disable-next-line react-hooks/exhaustive-deps
  }, [options, runId, sending])

  if (!question) return null

  return (
    <section
      aria-label="Question from the agent"
      className="mb-2 rounded-composer border-[0.5px] border-border-strong/60 bg-card p-2 shadow-[0_2px_8px_-1px_rgb(0_0_0/0.05),0_1px_2px_0_rgb(0_0_0/0.03),0_0_0_1px_var(--composer-ring)] motion-safe:animate-in motion-safe:fade-in motion-safe:slide-in-from-bottom-1 motion-safe:duration-200"
    >
      <h2 className="px-2 pt-2 pb-3 text-sm leading-6 font-normal">{question.text}</h2>

      {question.options.length > 0 && (
        <ul className="divide-y-[0.5px] divide-border">
          {question.options.map((option, index) => (
            <li key={option} className="py-0.5">
              <button type="button" disabled={sending} onClick={() => answer(option)} className={cn(ROW, 'enabled:hover:bg-accent')}>
                <Key>{index + 1}</Key>
                <span className="min-w-0 flex-1 text-sm">{option}</span>
              </button>
            </li>
          ))}
        </ul>
      )}

      <div
        className={cn(
          'flex items-center gap-1',
          question.options.length > 0 && 'border-t-[0.5px] border-border pt-0.5',
        )}
      >
        <button
          type="button"
          onClick={() => document.getElementById(MESSAGE_BOX_ID)?.focus()}
          className={cn(ROW, 'hover:bg-accent text-muted-foreground')}
        >
          <span className="grid size-8 shrink-0 place-items-center rounded-row bg-muted text-text-secondary">
            <Pencil className="size-4" aria-hidden />
          </span>
          <span className="text-sm">{question.options.length > 0 ? 'Something else' : 'Type your answer below'}</span>
        </button>
        <Button
          variant="secondary"
          disabled={sending}
          onClick={() => void send({ type: 'question.skip', runId })}
          title="Give up on this request: nothing will fly"
        >
          Skip
        </Button>
      </div>

      {reason && (
        <p role="status" className="px-2 pt-2 pb-1 text-xs text-text-secondary">
          {reason}
        </p>
      )}
    </section>
  )
}
