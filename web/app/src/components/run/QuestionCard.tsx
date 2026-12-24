import { useEffect, useState } from 'react'
import { CornerDownLeft, Pencil } from 'lucide-react'
import { sendCommand } from '@/commands/channel'
import { selectOpenQuestion } from '@/events'
import { COMPOSER_FRAME, FOCUS_RING, HOVER_TRANSITION } from '@/components/ui/surface'
import { Button } from '@/components/ui/button'
import { cn } from '@/lib/utils'
import { useRun } from '@/store/hooks'

/** The number on an option's left: the key that picks it. Round and 32 px, like the message box's plus. */
function Key({ children }: { children: React.ReactNode }) {
  return (
    <span className="grid size-8 shrink-0 place-items-center rounded-full bg-muted text-sm text-text-secondary tabular-nums">
      {children}
    </span>
  )
}

/**
 * A 40 px row (the task rows' height). Corners follow inner = outer − padding: the card has 24 px
 * corners and 5 px of padding and border, so a row's are about 20 px, which on a 40 px row is a
 * full pill. The 32 px keys inside it sit 4 px in, so theirs (16 px) follow the same rule.
 */
const ROW = cn(
  'flex min-h-10 w-full items-center gap-3 rounded-full px-1 text-left',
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
  const [typed, setTyped] = useState('')
  const questionId = question?.id
  const options = question?.options

  // A new question starts clean.
  useEffect(() => {
    setSending(false)
    setReason(null)
    setTyped('')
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
      className={cn(
        COMPOSER_FRAME,
        // 4 px in, like the slash menu: rows highlight inside it, and the round keys land 8 px in,
        // right above the message box's plus button.
        'mb-2 p-1 motion-safe:animate-in motion-safe:fade-in motion-safe:slide-in-from-bottom-1 motion-safe:duration-200',
      )}
    >
      <h2 className="px-3 pt-3 pb-2 text-sm leading-6 font-medium">{question.text}</h2>

      {question.options.length > 0 && (
        <ul className="divide-y-[0.5px] divide-border">
          {question.options.map((option, index) => (
            <li key={option} className="py-px">
              <button
                type="button"
                disabled={sending}
                onClick={() => answer(option)}
                className={cn(ROW, 'enabled:hover:bg-accent disabled:opacity-50')}
              >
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
        {/* Your own answer, typed in place: Enter sends it. */}
        <label className={cn(ROW, 'cursor-text hover:bg-accent focus-within:bg-accent focus-within:ring-2 focus-within:ring-ring')}>
          <span className="grid size-8 shrink-0 place-items-center rounded-full bg-muted text-text-secondary">
            <Pencil className="size-4" aria-hidden />
          </span>
          <input
            value={typed}
            onChange={(event) => setTyped(event.target.value)}
            onKeyDown={(event) => {
              if (event.key !== 'Enter' || event.nativeEvent.isComposing) return
              event.preventDefault()
              const text = typed.trim()
              if (text) answer(text)
            }}
            disabled={sending}
            maxLength={1000}
            placeholder={question.options.length > 0 ? 'Something else' : 'Type your answer'}
            aria-label="Your own answer"
            className="h-10 min-w-0 flex-1 bg-transparent text-sm outline-none placeholder:text-muted-foreground"
          />
          {typed.trim() !== '' && <CornerDownLeft className="mr-2 size-4 shrink-0 text-muted-foreground" aria-hidden />}
        </label>
        <Button
          variant="secondary"
          disabled={sending}
          // A pill with a 4 px margin, so it sits 8 px in and curves with the frame like the send button.
          className="mr-1 rounded-full! px-4"
          onClick={() => void send({ type: 'question.skip', runId })}
          title="Give up on this request: nothing will fly"
        >
          Skip
        </Button>
      </div>

      {reason && (
        <p role="status" className="px-3 pt-2 pb-2 text-xs text-text-secondary">
          {reason}
        </p>
      )}
    </section>
  )
}
