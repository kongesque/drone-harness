import { useId, useState } from 'react'
import { ArrowLeft } from 'lucide-react'
import { DoneTick } from '@/components/run/StatusIcon'
import { Button } from '@/components/ui/button'
import {
  categoryLabel,
  countsAsScore,
  episodeNote,
  failedCheck,
  interval,
  runDate,
  runError,
  runTitle,
  runWords,
  sortCategories,
  unfinished,
} from '@/lib/evaluation'
import { cn } from '@/lib/utils'
import { fetchRun, type EvaluationDetail, type EvaluationEpisode } from '@/sources/evaluation'
import { goToEvaluation } from '@/store/navigation'
import { LiveRun } from './LiveRun'
import { Chevron, Choices, Code, ConfirmButton, Declined, Group, Notice, Row, ScoreValue, Skeleton, StatusDot } from './parts'
import { ROW } from './rowStyle'
import { LIVE_MS, request, usePolled } from './server'
import { Simulator } from './Simulator'

const loadRun = (id: string) => fetchRun(id)
const runGoing = (detail: EvaluationDetail) => (detail.run.status === 'running' ? LIVE_MS : null)

/** A dot appears only when something is wrong; fine is just the grey tick. */
function Mark({ ok }: { ok: boolean }) {
  if (ok) return <DoneTick />
  return (
    <span className="grid size-[1.125rem] shrink-0 place-items-center" aria-hidden>
      <StatusDot tone="danger" />
    </span>
  )
}

/** `repeated`: the run flew each scenario more than once, so the row says which try this was. */
function EpisodeRow({ episode, repeated }: { episode: EvaluationEpisode; repeated: boolean }) {
  const [open, setOpen] = useState(false)
  const panelId = useId()
  const tag = !episode.passed ? 'Failed' : episode.strictPassed ? null : 'Wrong path'
  const note = episodeNote(episode.summary)
  return (
    <li>
      <button
        type="button"
        aria-expanded={open}
        aria-controls={open ? panelId : undefined}
        className={cn(ROW, open && 'items-start')}
        onClick={() => setOpen((value) => !value)}
      >
        <span className={cn('shrink-0', open && 'mt-0.5')}>
          <Mark ok={episode.passed && episode.strictPassed} />
        </span>
        <span className="min-w-0 flex-1 space-y-0.5">
          <span className={cn('block', open ? 'leading-snug' : 'truncate')}>{episode.command}</span>
          {repeated && <span className="block text-xs text-muted-foreground">Try {episode.repetition}</span>}
        </span>
        <span className={cn('flex shrink-0 items-center gap-3', open && 'mt-0.5')}>
          {tag ? (
            <span className="text-xs text-text-secondary">{tag}</span>
          ) : (
            <span className="sr-only">Passed</span>
          )}
          <Chevron open={open} />
        </span>
      </button>
      {open && (
        <div
          id={panelId}
          className="space-y-2.5 pr-4 pb-4 pl-[2.875rem] text-text-secondary motion-safe:animate-in motion-safe:fade-in motion-safe:duration-150"
        >
          {episode.plan ? <Code text={episode.plan} delimiter=";" /> : <p className="text-xs text-muted-foreground">No plan</p>}
          {episode.failedChecks.length > 0 && (
            <ul className="space-y-1 text-foreground tabular-nums">
              {episode.failedChecks.map((check) => (
                <li key={check.name}>{failedCheck(check)}</li>
              ))}
            </ul>
          )}
          {episode.passed && !episode.strictPassed && (
            <p>Did what was asked, but did not follow a correct path in order.</p>
          )}
          {note && <p>{note}</p>}
          <p className="text-xs text-muted-foreground tabular-nums">
            {episode.llmCalls} LLM {episode.llmCalls === 1 ? 'call' : 'calls'}, {episode.wallS} s
            {episode.runResult === 'timeout' && <span className="text-warn">, timed out</span>}
            {episode.providerError && <span className="text-warn">, model request failed</span>}
          </p>
        </div>
      )}
    </li>
  )
}

function Header({ title, sub }: { title: string; sub?: string }) {
  return (
    <header className="space-y-3">
      <Button variant="ghost" className="-ml-3 font-normal" onClick={() => goToEvaluation()}>
        <ArrowLeft aria-hidden />
        Evaluation
      </Button>
      <div className="space-y-1">
        <h1 className="min-h-9 text-2xl font-medium wrap-anywhere">{title}</h1>
        <p className="min-h-[1.375rem] text-text-secondary">{sub}</p>
      </div>
    </header>
  )
}

/** One run: its score, by category, and every flight with why it failed. */
export function RunDetail({ id }: { id: string }) {
  const { value, error, reload } = usePolled(id, loadRun, runGoing)
  const [filter, setFilter] = useState<'all' | 'failed'>('all')
  const [stopDeclined, setStopDeclined] = useState<string | null>(null)
  if (!value) {
    return (
      <>
        <Header title={error ? 'Run' : ''} />
        {error ? <Notice tone="warn">{error}</Notice> : <Skeleton />}
      </>
    )
  }
  const { run, episodes } = value
  const failed = episodes.filter((episode) => !(episode.passed && episode.strictPassed))
  const activeFilter = filter === 'failed' && failed.length > 0 ? 'failed' : 'all'
  const shown = activeFilter === 'failed' ? failed : episodes
  const categories = sortCategories(run.byCategory)
  const countOnly = !countsAsScore(run)
  return (
    <>
      <Header title={runTitle(run)} sub={runDate(run)} />
      {error && <Notice tone="warn">{error}</Notice>}
      {run.status === 'running' && (
        <Simulator live words={runWords(run)} note={stopDeclined && <Declined reason={stopDeclined} />}>
          <LiveRun run={run} onStopped={reload} onDeclined={setStopDeclined} />
        </Simulator>
      )}
      {run.error && <Notice tone="danger">{runError(run.error)}</Notice>}

      {run.completed > 0 && (
        <Group label="Flights on the correct path">
          <Row label="All">
            <ScoreValue passed={run.strictPassed} total={run.completed} countOnly={countOnly} primary />
          </Row>
          {categories.map(([name, category]) => (
            <Row key={name} label={categoryLabel(name)}>
              <ScoreValue passed={category.strictPassed} total={category.total} countOnly={countOnly} />
            </Row>
          ))}
          {!countOnly && <Row label="95% interval">{interval(run.interval)}</Row>}
          <Row label="Did what was asked, on any path">
            <ScoreValue passed={run.passed} total={run.completed} countOnly={countOnly} />
          </Row>
          {run.providerErrors > 0 && (
            <Row label="Failed model requests">
              <span className="text-warn">{run.providerErrors}</span>
            </Row>
          )}
        </Group>
      )}
      {run.status !== 'running' && run.status !== 'completed' && (
        <p className={cn('px-1', run.status === 'cancelled' ? 'text-text-secondary' : run.status === 'error' ? 'text-danger' : 'text-warn')}>
          {unfinished(run)}
        </p>
      )}

      <Group
        label="Flights"
        aside={
          failed.length > 0 && (
            <Choices
              label="Show flights"
              value={activeFilter}
              onChange={setFilter}
              options={[
                { value: 'all', label: 'All', count: episodes.length },
                { value: 'failed', label: 'Failed', count: failed.length },
              ]}
            />
          )
        }
      >
        {shown.length > 0 ? (
          <ul className="divide-y-[0.5px] divide-border">
            {shown.map((episode) => (
              <EpisodeRow key={episode.index} episode={episode} repeated={run.repetitions > 1} />
            ))}
          </ul>
        ) : (
          <p className="px-4 py-4 text-text-secondary">No flights yet</p>
        )}
      </Group>

      {run.status !== 'running' && <DeleteRun id={run.id} />}
    </>
  )
}

/** Deletes a finished run's folder on the server, then goes back to the list. */
function DeleteRun({ id }: { id: string }) {
  const [declined, setDeclined] = useState<string | null>(null)
  return (
    <section className="space-y-2">
      <ConfirmButton
        label="Delete run"
        confirm="Delete for good?"
        act={async () => {
          const reason = await request({ type: 'benchmark.delete', id })
          if (reason === null) goToEvaluation({ replace: true })
          return reason
        }}
        onDeclined={setDeclined}
      />
      {declined && (
        <p className="px-1 text-xs">
          <Declined reason={declined} />
        </p>
      )}
    </section>
  )
}
