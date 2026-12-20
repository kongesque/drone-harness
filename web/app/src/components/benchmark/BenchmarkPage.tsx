import { Fragment, useEffect, useRef, useState, type ReactNode } from 'react'
import { ArrowLeft, ChevronRight } from 'lucide-react'
import { RadioGroup } from 'radix-ui'
import { sendCommand } from '@/commands/channel'
import { DoneTick } from '@/components/run/StatusIcon'
import { Button } from '@/components/ui/button'
import { FOCUS_RING, HOVER_TRANSITION } from '@/components/ui/surface'
import {
  STATUS_LABEL,
  categoryLabel,
  duration,
  episodeNote,
  failedCheck,
  percent,
  runDate,
  runSetup,
  sortCategories,
} from '@/lib/benchmark'
import { cn } from '@/lib/utils'
import {
  fetchBenchmark,
  fetchBenchmarks,
  type BenchmarkDetail,
  type BenchmarkEpisode,
  type BenchmarkList,
  type BenchmarkRun,
} from '@/sources/benchmarks'
import { goToBenchmark, watchLive } from '@/store/navigation'
import { usePageStore } from '@/store/page'

/**
 * The Benchmark page: the Talk-to-Fly baseline runs, flown in the simulator and graded from
 * ground truth. The list shows the run still going, with its progress, over the finished ones;
 * a run opens to its score, by category, and every episode with why it failed. Runs are started
 * from the server's command line; the page reads them, and can stop the one going.
 *
 * It follows the Settings look: small grey labels over grouped cards, one hairline between rows,
 * and colour only where something went wrong.
 */

const POLL_MS = 2000
const RETRY_MS = 4000

/**
 * Loads what `key` names, and again every two seconds while `again` says the answer can still
 * change. Pass functions defined once, outside the component, so the polling does not restart.
 */
function usePolled<T>(key: string, load: (key: string) => Promise<T>, again: (value: T) => boolean) {
  const [state, setState] = useState<{ key: string; value?: T; error?: string }>({ key })
  useEffect(() => {
    let disposed = false
    let next: ReturnType<typeof setTimeout> | undefined
    async function poll() {
      try {
        const value = await load(key)
        if (disposed) return
        setState({ key, value })
        if (again(value)) next = setTimeout(() => void poll(), POLL_MS)
      } catch (error) {
        if (disposed) return
        setState((s) => ({
          key,
          value: s.key === key ? s.value : undefined,
          error: error instanceof Error ? error.message : String(error),
        }))
        next = setTimeout(() => void poll(), RETRY_MS)
      }
    }
    void poll()
    return () => {
      disposed = true
      clearTimeout(next)
    }
  }, [key, load, again])
  return state.key === key ? state : { key }
}

function StatusDot({ tone }: { tone: 'warn' | 'danger' }) {
  return <span className={cn('size-1.5 shrink-0 rounded-full', tone === 'danger' ? 'bg-danger' : 'bg-warn')} aria-hidden />
}

function Notice({ tone, children }: { tone: 'warn' | 'danger'; children: ReactNode }) {
  return (
    <p role="status" className={cn('flex items-center gap-2 px-1 text-xs', tone === 'danger' ? 'text-danger' : 'text-warn')}>
      <StatusDot tone={tone} />
      <span>{children}</span>
    </p>
  )
}

function Group({ label, aside, note, children }: { label: string; aside?: ReactNode; note?: ReactNode; children: ReactNode }) {
  return (
    <section className="space-y-2">
      {aside ? (
        <div className="flex items-center justify-between gap-4 px-1">
          <h2 className="shrink-0 text-xs text-muted-foreground">{label}</h2>
          {aside}
        </div>
      ) : (
        <h2 className="px-1 text-xs text-muted-foreground">{label}</h2>
      )}
      <div className="divide-y-[0.5px] divide-border overflow-hidden rounded-dialog bg-card">{children}</div>
      {note && <div className="px-1 text-xs text-muted-foreground">{note}</div>}
    </section>
  )
}

function Row({ label, children }: { label: ReactNode; children: ReactNode }) {
  return (
    <div className="flex min-h-12 items-center justify-between gap-4 px-4 py-2">
      <span className="min-w-0">{label}</span>
      <span className="shrink-0 text-right text-text-secondary tabular-nums">{children}</span>
    </div>
  )
}

/** Count in quiet grey on the left, percentage aligned in a fixed right column so rows scan straight down. */
function ScoreValue({ passed, total, primary }: { passed: number; total: number; primary?: boolean }) {
  if (total <= 0) return <span className="text-muted-foreground">—</span>
  return (
    <span className="inline-flex items-baseline gap-3 tabular-nums">
      <span className="text-xs text-muted-foreground">
        {passed} / {total}
      </span>
      <span className={cn('w-14 text-right text-foreground', primary && 'text-lg font-medium')}>
        {percent(passed, total)}
      </span>
    </span>
  )
}

const ROW = cn(
  'group flex min-h-14 w-full items-center gap-3 px-4 py-3 text-left hover:bg-accent focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring focus-visible:outline-none',
  HOVER_TRANSITION,
)

function Chevron({ open }: { open?: boolean }) {
  return (
    <ChevronRight
      className={cn(
        'size-4 shrink-0 text-muted-foreground/70 transition-[transform,color] duration-200 ease-soft group-hover:text-foreground',
        open && 'rotate-90 text-muted-foreground',
      )}
      aria-hidden
    />
  )
}

/** A dot appears only when something is wrong; fine is just the grey tick. */
function Mark({ ok }: { ok: boolean }) {
  if (ok) return <DoneTick />
  return (
    <span className="grid size-[1.125rem] shrink-0 place-items-center" aria-hidden>
      <StatusDot tone="danger" />
    </span>
  )
}

function Header({ title, sub, back }: { title: string; sub?: ReactNode; back?: boolean }) {
  return (
    <header className="space-y-3">
      {back && (
        <Button variant="ghost" className="-ml-3 font-normal" onClick={() => goToBenchmark()}>
          <ArrowLeft aria-hidden />
          Benchmark
        </Button>
      )}
      <div className="space-y-1">
        <h1 className="text-2xl font-medium">{title}</h1>
        {sub !== undefined && <div className="text-text-secondary">{sub}</div>}
      </div>
    </header>
  )
}

function Skeleton() {
  return (
    <div className="appear-late space-y-2" aria-hidden>
      <div className="h-[1.125rem]" />
      <div className="divide-y-[0.5px] divide-border overflow-hidden rounded-dialog bg-card">
        {['w-1/3', 'w-1/2', 'w-2/5'].map((width) => (
          <div key={width} className="flex h-14 items-center px-4">
            <div className={cn('h-3.5 rounded-full bg-muted motion-safe:animate-pulse', width)} />
          </div>
        ))}
      </div>
    </div>
  )
}

/** Stopping a long run cannot be undone, so it takes a second click. */
function StopButton({ onDeclined }: { onDeclined: (reason: string | null) => void }) {
  const [confirming, setConfirming] = useState(false)
  useEffect(() => {
    if (!confirming) return
    const timer = setTimeout(() => setConfirming(false), 3000)
    return () => clearTimeout(timer)
  }, [confirming])
  const stop = async () => {
    if (!confirming) {
      onDeclined(null)
      setConfirming(true)
      return
    }
    setConfirming(false)
    const result = await sendCommand({ type: 'safety.stop', action: 'land' })
    onDeclined(result && !result.accepted ? (result.reason ?? 'The request was not sent.') : null)
  }
  return (
    <Button
      variant={confirming ? 'danger' : 'secondary'}
      className={cn('font-normal', !confirming && 'text-danger')}
      onClick={() => void stop()}
    >
      {confirming ? 'Stop run?' : 'Stop'}
    </Button>
  )
}

/** The run still going: how far it has got, how it is scoring, and what is flying now. */
function LiveRun({ run, open }: { run: BenchmarkRun; open?: () => void }) {
  const [declined, setDeclined] = useState<string | null>(null)
  const done = run.total > 0 ? Math.min(1, Math.max(0, run.completed / run.total)) : 0
  return (
    <Group
      label="Running"
      aside={open && <span className="min-w-0 truncate text-xs text-muted-foreground">{runSetup(run)}</span>}
      note={
        declined && (
          <span className="inline-flex items-center gap-2 text-warn">
            <StatusDot tone="warn" />
            <span>{declined}</span>
          </span>
        )
      }
    >
      <div className="space-y-3 px-4 py-4">
        <div className="flex items-baseline justify-between gap-4 tabular-nums">
          <span>
            <span className="text-lg font-medium">{run.completed}</span>{' '}
            <span className="text-muted-foreground">of {run.total}</span>
          </span>
          {run.completed > 0 && (
            <span>
              <span className="text-lg font-medium">{percent(run.passed, run.completed)}</span>{' '}
              <span className="text-muted-foreground">passed</span>
            </span>
          )}
        </div>
        <div
          role="progressbar"
          aria-label="Episodes flown"
          aria-valuemin={0}
          aria-valuemax={run.total}
          aria-valuenow={run.completed}
          className="h-1 overflow-hidden rounded-full bg-accent"
        >
          <div className="h-full rounded-full bg-foreground transition-[width] duration-300 ease-soft" style={{ width: `${done * 100}%` }} />
        </div>
      </div>
      {run.current && (
        <div className="space-y-0.5 px-4 py-3">
          <p className="text-xs text-muted-foreground">
            Now flying · {categoryLabel(run.current.category)}
            {run.repetitions > 1 && ` · run ${run.current.repetition}`}
          </p>
          <p className="truncate">{run.current.command}</p>
        </div>
      )}
      <div className="flex flex-wrap items-center justify-between gap-3 px-4 py-3">
        <span className="text-xs text-muted-foreground tabular-nums">{duration(run.elapsedS)}</span>
        <div className="flex items-center gap-2">
          <StopButton onDeclined={setDeclined} />
          <Button variant="secondary" className="font-normal" onClick={watchLive}>
            Watch
          </Button>
          {open && (
            <Button variant="secondary" className="font-normal" onClick={open}>
              Results
            </Button>
          )}
        </div>
      </div>
    </Group>
  )
}

function RunRow({ run }: { run: BenchmarkRun }) {
  const unfinished = run.status !== 'completed'
  const tone = run.status === 'error' ? 'danger' : run.status === 'interrupted' ? 'warn' : null
  return (
    <li>
      <button type="button" className={ROW} onClick={() => goToBenchmark(run.id)}>
        <span className="min-w-0 flex-1 space-y-0.5">
          <span className="block truncate">{runDate(run)}</span>
          <span className="block truncate text-xs text-muted-foreground">{runSetup(run)}</span>
        </span>
        <span className="shrink-0 space-y-0.5 text-right tabular-nums">
          <span className="block">{percent(run.passed, run.completed)}</span>
          {unfinished ? (
            <span className="inline-flex items-center justify-end gap-1.5 text-xs text-muted-foreground">
              {tone && <StatusDot tone={tone} />}
              <span className={cn(tone === 'danger' && 'text-danger', tone === 'warn' && 'text-warn')}>
                {STATUS_LABEL[run.status]}
              </span>
              <span>
                · {run.completed} / {run.total}
              </span>
            </span>
          ) : (
            <span className="block text-xs text-muted-foreground">
              {run.passed} / {run.completed}
            </span>
          )}
        </span>
        <Chevron />
      </button>
    </li>
  )
}

const loadList = () => fetchBenchmarks()
const listGoing = (list: BenchmarkList) => list.active !== null
const loadRun = (id: string) => fetchBenchmark(id)
const runGoing = (detail: BenchmarkDetail) => detail.run.status === 'running'

const START_COMMAND = '.venv/bin/python -m drone_harness --baseline'

function RunList() {
  const { value, error } = usePolled('list', loadList, listGoing)
  const active = value?.runs.find((run) => run.id === value.active)
  const finished = value?.runs.filter((run) => run.id !== value.active) ?? []
  return (
    <>
      <Header title="Benchmark" sub="Talk-to-Fly scenarios flown in the simulator and graded from ground truth." />
      {error && <Notice tone="warn">{error}</Notice>}
      {!value && !error && <Skeleton />}
      {active && <LiveRun run={active} open={() => goToBenchmark(active.id)} />}
      {value && finished.length > 0 && (
        <Group
          label="Runs"
          note={
            <>
              Start a run from <code className="font-mono text-text-secondary">server/</code> with{' '}
              <code className="font-mono text-text-secondary">{START_COMMAND}</code>
            </>
          }
        >
          <ul className="divide-y-[0.5px] divide-border">
            {finished.map((run) => (
              <RunRow key={run.id} run={run} />
            ))}
          </ul>
        </Group>
      )}
      {value && !active && finished.length === 0 && (
        <div className="space-y-2 rounded-dialog bg-card p-4">
          <p className="text-text-secondary">No runs yet</p>
          <p className="text-xs text-muted-foreground">
            Start a run from <code className="font-mono text-text-secondary">server/</code>:
          </p>
          <code className="scrollbar-quiet block overflow-x-auto rounded-inset bg-muted px-2.5 py-1.5 font-mono text-xs whitespace-nowrap text-foreground">
            {START_COMMAND}
          </code>
        </div>
      )}
    </>
  )
}

/** Wraps a delimited identifier (DSL `;` or scenario `_`) at its delimiters without altering copied text. */
function BreakableText({ text, delimiter }: { text: string; delimiter: string }) {
  const parts = text.split(delimiter)
  return parts.map((part, index) => (
    <Fragment key={index}>
      {part}
      {index < parts.length - 1 && (
        <>
          {delimiter}
          <wbr />
        </>
      )}
    </Fragment>
  ))
}

function PlanCode({ plan }: { plan: string }) {
  return (
    <code className="block rounded-inset bg-muted px-2.5 py-1.5 font-mono text-xs leading-5 wrap-anywhere text-foreground">
      <BreakableText text={plan} delimiter=";" />
    </code>
  )
}

/** `repeated`: the run flew each scenario more than once, so the row says which time this was. */
function EpisodeRow({ episode, repeated }: { episode: BenchmarkEpisode; repeated: boolean }) {
  const [open, setOpen] = useState(false)
  const tag = !episode.passed ? 'Failed' : episode.strictPassed ? null : 'Off path'
  const note = episodeNote(episode.summary)
  return (
    <li>
      <button
        type="button"
        aria-expanded={open}
        className={cn(ROW, open && 'items-start')}
        onClick={() => setOpen((value) => !value)}
      >
        <span className={cn('shrink-0', open && 'mt-0.5')}>
          <Mark ok={episode.passed} />
        </span>
        <span className="min-w-0 flex-1 space-y-0.5">
          <span className={cn('block', open ? 'leading-snug' : 'truncate')}>{episode.command}</span>
          <span className={cn('block text-xs text-muted-foreground', open ? 'wrap-anywhere' : 'truncate')}>
            {open ? <BreakableText text={episode.scenario} delimiter="_" /> : episode.scenario}
            {repeated && ` · run ${episode.repetition}`}
          </span>
        </span>
        <span className={cn('flex shrink-0 items-center gap-3', open && 'mt-0.5')}>
          {tag ? (
            <span className={cn('text-xs', episode.passed ? 'text-muted-foreground' : 'text-text-secondary')}>
              {tag}
            </span>
          ) : (
            <span className="sr-only">Passed</span>
          )}
          <Chevron open={open} />
        </span>
      </button>
      {open && (
        <div className="space-y-2.5 pr-4 pb-4 pl-[2.875rem] text-text-secondary motion-safe:animate-in motion-safe:fade-in motion-safe:duration-150">
          {episode.plan ? <PlanCode plan={episode.plan} /> : <p className="text-xs text-muted-foreground">No plan</p>}
          {episode.failedChecks.length > 0 && (
            <ul className="space-y-1 text-foreground tabular-nums">
              {episode.failedChecks.map((check) => (
                <li key={check.name}>{failedCheck(check)}</li>
              ))}
            </ul>
          )}
          {episode.passed && !episode.strictPassed && (
            <p>Met every check, but did not follow a reference plan in order.</p>
          )}
          {note && <p>{note}</p>}
          <p className="flex flex-wrap items-center gap-x-1.5 gap-y-0.5 text-xs text-muted-foreground tabular-nums">
            <span>
              {episode.llmCalls} LLM {episode.llmCalls === 1 ? 'call' : 'calls'}
            </span>
            <span aria-hidden>·</span>
            <span>{episode.wallS} s</span>
            {episode.runResult === 'timeout' && (
              <>
                <span aria-hidden>·</span>
                <span className="text-warn">Timed out</span>
              </>
            )}
            {episode.providerError && (
              <>
                <span aria-hidden>·</span>
                <span className="text-warn">Provider error</span>
              </>
            )}
          </p>
        </div>
      )}
    </li>
  )
}

function Filter({
  value,
  onChange,
  counts,
}: {
  value: 'all' | 'failed'
  onChange: (value: 'all' | 'failed') => void
  counts: Record<'all' | 'failed', number>
}) {
  return (
    <RadioGroup.Root
      value={value}
      onValueChange={(next) => onChange(next as 'all' | 'failed')}
      aria-label="Show episodes"
      orientation="horizontal"
      className="inline-flex rounded-row bg-card p-0.5"
    >
      {(['all', 'failed'] as const).map((option) => (
        <RadioGroup.Item
          key={option}
          value={option}
          className={cn(
            'inline-flex h-6 items-center gap-1.5 rounded-[8px] px-2.5 text-xs tabular-nums outline-none',
            HOVER_TRANSITION,
            FOCUS_RING,
            'text-muted-foreground hover:text-foreground data-[state=checked]:bg-accent data-[state=checked]:text-foreground',
          )}
        >
          <span>{option === 'all' ? 'All' : 'Failed'}</span>
          <span className="text-muted-foreground">{counts[option]}</span>
        </RadioGroup.Item>
      ))}
    </RadioGroup.Root>
  )
}

function RunDetail({ id }: { id: string }) {
  const { value, error } = usePolled(id, loadRun, runGoing)
  const [filter, setFilter] = useState<'all' | 'failed'>('all')
  if (!value) {
    const fallbackTitle = runDate({ id, started: null })
    return (
      <>
        <Header title={fallbackTitle !== id ? fallbackTitle : 'Benchmark'} sub={error ? undefined : <span className="block h-[1.375rem]" />} back />
        {error ? <Notice tone="warn">{error}</Notice> : <Skeleton />}
      </>
    )
  }
  const { run, episodes } = value
  const failed = episodes.filter((episode) => !episode.passed)
  const activeFilter = filter === 'failed' && failed.length > 0 ? 'failed' : 'all'
  const shown = activeFilter === 'failed' ? failed : episodes
  const categories = sortCategories(run.byCategory)
  const statusTone = run.status === 'error' ? 'danger' : run.status === 'interrupted' ? 'warn' : null
  return (
    <>
      <Header
        title={runDate(run)}
        sub={`${runSetup(run)} · ${run.scenarioCount} ${run.scenarioCount === 1 ? 'scenario' : 'scenarios'}${run.repetitions > 1 ? ` × ${run.repetitions}` : ''}`}
        back
      />
      {run.status === 'running' && <LiveRun run={run} />}

      <Group
        label="Score"
        note={
          run.error && (
            <span className="inline-flex items-center gap-2 text-danger">
              <StatusDot tone="danger" />
              <span>{run.error}</span>
            </span>
          )
        }
      >
        <Row label="Passed">
          <ScoreValue passed={run.passed} total={run.completed} primary />
        </Row>
        <Row label="Reference path">
          <ScoreValue passed={run.strictPassed} total={run.completed} />
        </Row>
        {run.providerErrors > 0 && (
          <Row label="Provider errors">
            <span className="inline-flex items-center gap-1.5 text-warn">
              <StatusDot tone="warn" />
              {run.providerErrors}
            </span>
          </Row>
        )}
        {run.status === 'completed' && <Row label="Duration">{duration(run.elapsedS)}</Row>}
        {run.status !== 'running' && run.status !== 'completed' && (
          <Row label="Status">
            <span className="inline-flex flex-wrap items-center justify-end gap-1.5">
              {statusTone && <StatusDot tone={statusTone} />}
              <span className={cn(statusTone === 'danger' ? 'text-danger' : statusTone === 'warn' ? 'text-warn' : 'text-foreground')}>
                {STATUS_LABEL[run.status]}
              </span>
              <span className="text-muted-foreground">
                · {run.completed} / {run.total} · {duration(run.elapsedS)}
              </span>
            </span>
          </Row>
        )}
      </Group>

      {categories.length > 0 && (
        <Group label="By category">
          {categories.map(([name, category]) => (
            <Row key={name} label={categoryLabel(name)}>
              <ScoreValue passed={category.passed} total={category.total} />
            </Row>
          ))}
        </Group>
      )}

      <Group
        label="Episodes"
        aside={failed.length > 0 && <Filter value={activeFilter} onChange={setFilter} counts={{ all: episodes.length, failed: failed.length }} />}
      >
        {shown.length > 0 ? (
          <ul className="divide-y-[0.5px] divide-border">
            {shown.map((episode) => (
              <EpisodeRow key={episode.index} episode={episode} repeated={run.repetitions > 1} />
            ))}
          </ul>
        ) : (
          <p className="px-4 py-4 text-text-secondary">No episodes yet</p>
        )}
      </Group>
    </>
  )
}

export function BenchmarkPage() {
  const id = usePageStore((state) => (state.page.kind === 'benchmark' ? state.page.id : null))
  const scrollRef = useRef<HTMLDivElement>(null)
  useEffect(() => {
    scrollRef.current?.scrollTo(0, 0)
  }, [id])
  return (
    <div ref={scrollRef} className="scrollbar-quiet min-h-0 flex-1 overflow-y-auto px-4 [scrollbar-gutter:stable_both-edges] sm:px-6">
      <div className="mx-auto w-full max-w-[760px] space-y-8 pt-14 pb-24 sm:pt-16">
        {id === null ? <RunList /> : <RunDetail key={id} id={id} />}
      </div>
    </div>
  )
}
