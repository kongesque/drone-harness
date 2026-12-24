import { useRun } from '@/store/hooks'
import { cn } from '@/lib/utils'
import { useEntrance } from './entrance'

/**
 * The questions the agent asked in this run, in the thread, each with the answer it got. A question
 * still waiting is not here: it is docked over the message box (QuestionCard). One that ended with no
 * answer stays, so the thread says why the run went no further.
 */
export function QuestionThread({ runId }: { runId: string }) {
  const questions = useRun(runId, (run) => run.questions)
  const open = useRun(runId, (run) => run.phase === 'awaiting_reply')
  const entrance = useEntrance('motion-safe:animate-in motion-safe:fade-in motion-safe:duration-200')
  const shown = questions?.filter((_, index) => !(open && index === questions.length - 1))
  if (!shown || shown.length === 0) return null

  return (
    <div className="mb-4 space-y-4">
      {shown.map((question) => (
        <div key={question.id} className={cn('space-y-4', entrance)}>
          <p className="leading-6">{question.text}</p>
          {question.answer !== undefined && (
            <div className="ml-auto w-fit max-w-[85%] rounded-composer bg-card px-4 py-2.5 leading-6 wrap-anywhere">{question.answer}</div>
          )}
        </div>
      ))}
    </div>
  )
}
