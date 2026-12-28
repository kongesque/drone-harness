import { Check, X } from 'lucide-react'
import { foundLook, onTheWay, type LookState } from '@/events'
import { SightBox } from '@/components/state/SightBox'
import { aThing, distanceOf, inASentence } from '@/lib/labels'
import { cn } from '@/lib/utils'
import { useRun } from '@/store/hooks'

/** What a picture shows, in words. */
function lookInWords(look: LookState): string {
  const { seen, seenAs, headingDeg, check } = look
  if (onTheWay(look)) {
    if (!seen) return 'Out of sight'
    return `${aThing(seen)}, ${look.distanceCm ? `about ${distanceOf(look)} away` : 'too near to measure'}`
  }
  const what = seen
    ? `${check ? 'Checked: ' : ''}${aThing(seen)}${seenAs ? ` (it looks like ${aThing(seenAs)})` : ''}`
    : check
      ? 'Checked: not there'
      : 'Not here'
  return `${what} · heading ${headingDeg}°`
}

/** What the drone says of a thing it looked at closely, in the vision LLM's words, or that no LLM could check it. */
function verdictInWords({ wanted, fits, what }: NonNullable<LookState['verdict']>): string {
  if (fits === null) return `I couldn't check that this is the ${wanted}.`
  if (fits) return `I see ${what ? inASentence(what) : `the ${wanted}`}.`
  return what ? `This is ${inASentence(what)}, not the ${wanted}.` : `This isn't the ${wanted}.`
}

/** `searching` while the search goes on after a thing that was not the one. */
function Verdict({ verdict, className, searching = false }: { verdict: NonNullable<LookState['verdict']>; className?: string; searching?: boolean }) {
  const { fits } = verdict
  if (fits === null) return <span className={cn('text-xs text-warn', className)}>{verdictInWords(verdict)}</span>
  const Icon = fits ? Check : X
  return (
    <span className={cn('flex gap-1.5 text-sm leading-5', className)}>
      <Icon className={cn('mt-0.5 size-4 shrink-0', fits ? 'text-ok' : 'text-warn')} strokeWidth={2.5} aria-hidden />
      <span>
        {verdictInWords(verdict)}
        {!fits && searching && <span className="text-text-secondary"> I'll keep looking.</span>}
      </span>
    </span>
  )
}

/** One picture of a search with its box. */
function Photo({ look, small = false }: { look: LookState; small?: boolean }) {
  return (
    <span className="relative block aspect-[4/3] w-full overflow-hidden rounded-row bg-muted">
      {look.image && <img src={look.image} alt={lookInWords(look)} className="size-full object-cover" />}
      {look.seen && look.box && !small && (
        <SightBox sight={{ name: look.seen, confidence: look.confidence ?? 0, box: look.box }} wanted wrong={look.verdict?.fits === false} distance={distanceOf(look)} />
      )}
    </span>
  )
}

/**
 * A search under its step: the newest picture while it goes on, and a strip of the circle, one
 * place for each direction, that fills as the drone turns. A direction where something was seen has
 * a green edge, or an amber one if the vision LLM said it is something else, which is then told below. The strip has all its places from the start, so the list does not grow as it fills.
 */
export function SearchView({ runId, taskId }: { runId: string; taskId: string }) {
  const looks = useRun(runId, (run) => run.tasks[taskId]?.looks)
  const active = useRun(runId, (run) => run.tasks[taskId]?.status === 'running')
  if (!looks?.length) return null
  const newest = looks[looks.length - 1]
  if (onTheWay(newest)) return <WayView looks={looks} active={active === true} />
  const circle = looks.filter((look) => look.look !== null)
  const passedBy = looks.filter((look) => look.verdict?.fits === false && (look !== newest || !active))

  return (
    <div className="space-y-2 pt-1 pb-3 pl-7">
      {active && (
        <figure className="max-w-sm">
          <Photo look={newest} />
          <figcaption className="mt-1.5 text-xs tabular-nums text-muted-foreground">
            {newest.verdict ? <Verdict verdict={newest.verdict} searching className="text-foreground" /> : lookInWords(newest)}
          </figcaption>
        </figure>
      )}
      <ol className="flex max-w-sm gap-1" aria-label="Pictures of the search">
        {Array.from({ length: newest.of }, (_, index) => {
          const look = circle.find((each) => each.look === index + 1)
          return (
            <li
              key={index}
              title={look && lookInWords(look)}
              className={cn('min-w-0 flex-1 rounded-row border-2 border-transparent', look?.seen && (look.passedBy ? 'border-warn' : 'border-ok'))}
            >
              {look ? <Photo look={look} small /> : <span className="block aspect-[4/3] rounded-row bg-muted/50" />}
            </li>
          )
        })}
      </ol>
      {passedBy.length > 0 && (
        <ul className="max-w-sm space-y-1" aria-label="Passed by">
          {passedBy.map((look, index) => (
            <li key={index}>{look.verdict && <Verdict verdict={look.verdict} />}</li>
          ))}
        </ul>
      )}
    </div>
  )
}

/** A flight up to a thing, under its step: the newest picture while it goes on, and one for each stop with the distance. */
function WayView({ looks, active }: { looks: LookState[]; active: boolean }) {
  const newest = looks[looks.length - 1]
  const refused = newest.verdict?.fits === false
  return (
    <div className="space-y-2 pt-1 pb-3 pl-7">
      {active && (
        <figure className="max-w-sm">
          <Photo look={newest} />
          <figcaption className="mt-1.5 text-xs tabular-nums text-muted-foreground">
            {newest.verdict ? <Verdict verdict={newest.verdict} className="text-foreground" /> : lookInWords(newest)}
          </figcaption>
        </figure>
      )}
      <ol className="flex max-w-sm gap-1" aria-label="Stops on the way">
        {looks.map((look, index) => (
          <li key={index} title={lookInWords(look)} className="w-1/6 min-w-0">
            <span className={cn('block rounded-row border-2', !look.seen || look.verdict?.fits === false ? 'border-warn' : 'border-ok')}>
              <Photo look={look} small />
            </span>
            <span className="mt-0.5 block text-center text-xs tabular-nums text-muted-foreground">{distanceOf(look) ?? '–'}</span>
          </li>
        ))}
      </ol>
      {!active && refused && newest.verdict && <Verdict verdict={newest.verdict} />}
    </div>
  )
}

/**
 * What the run found, as a photo in its report, since the steps fold away when it succeeds. The picture from near by
 * takes the place of the one it was found on.
 */
export function FoundPhotos({ runId }: { runId: string }) {
  const tasks = useRun(runId, (run) => run.tasks)
  const order = useRun(runId, (run) => run.taskOrder)
  const photos = (order ?? []).flatMap((id) => {
    const task = tasks?.[id]
    const look = task?.status === 'verified' ? foundLook(task.looks) : undefined
    return look ? [{ id, look }] : []
  })
  const found = photos.filter((_, i) => !(photos[i + 1] && onTheWay(photos[i + 1].look)))
  if (found.length === 0) return null
  return (
    <div className="space-y-3 py-2">
      {found.map(({ id, look }) => (
        <figure key={id} className="max-w-md">
          <Photo look={look} />
          {look.verdict && (
            <figcaption className="mt-1.5">
              <Verdict verdict={look.verdict} />
            </figcaption>
          )}
          {look.seenAs && !look.verdict?.fits && (
            <figcaption className="mt-1.5 text-xs text-muted-foreground">
              It looks like {aThing(look.seenAs)} to me, but I sometimes mix up bags.
            </figcaption>
          )}
        </figure>
      ))}
    </div>
  )
}
