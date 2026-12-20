import { Fragment, useEffect, useId, useRef, useState, type ReactNode } from 'react'
import { ArrowLeft, ChevronRight } from 'lucide-react'
import { RadioGroup } from 'radix-ui'
import { createLiveChannel } from '@/commands/live'
import { DoneTick } from '@/components/run/StatusIcon'
import { SimulationCamera } from '@/components/state/DroneCamera'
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
import { MODELS } from '@/lib/models'
import { cn } from '@/lib/utils'
import type { ClientMessage, ThinkingEffort } from '@/events/types'
import {
  fetchBenchmark,
  fetchBenchmarks,
  isNotFoundError,
  type BenchmarkDetail,
  type BenchmarkEpisode,
  type BenchmarkList,
  type BenchmarkRun,
} from '@/sources/benchmarks'
import { useLiveStore } from '@/store/live'
import { useMissionStore } from '@/store/mission'
import { goToBenchmark } from '@/store/navigation'
import { usePageStore } from '@/store/page'

/**
 * The Benchmark page: the Talk-to-Fly baseline runs, flown in the simulator and graded from
 * ground truth. The list shows the run still going, with its progress, over the finished ones;
 * a run opens to its score, by category, and every episode with why it failed. The page starts a
 * run with a model, thinking level and size, shows the flight in 3D while it goes, stops it, and
 * deletes finished runs. It only shows on a benchmark server (`--baseline`).
 *
 * It follows the Settings look: small grey labels over grouped cards, one hairline between rows,
 * and colour only where something went wrong.
 */

const POLL_MS = 2000
const RETRY_MS = 4000

/** Benchmark requests go to the flight server, even while a saved mission is open behind the page. */
const server = createLiveChannel()

async function request(message: ClientMessage): Promise<string | null> {
  const result = await server.send(message)
  return result && !result.accepted ? (result.reason ?? 'The request was not sent.') : null
}

/**
 * Loads what `key` names, and again every two seconds while `again` says the answer can still
 * change. Pass functions defined once, outside the component, so the polling does not restart.
 */
function usePolled<T>(key: string, load: (key: string) => Promise<T>, again: (value: T) => boolean) {
  const [state, setState] = useState<{ key: string; value?: T; error?: string }>({ key })
  // Bumped to load again now, after the page changed something (a run started).
  const [nonce, setNonce] = useState(0)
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
        const missing = isNotFoundError(error)
        setState((s) => ({
          key,
          value: !missing && s.key === key ? s.value : undefined,
          error: error instanceof Error ? error.message : String(error),
        }))
        if (!missing) next = setTimeout(() => void poll(), RETRY_MS)
      }
    }
    void poll()
    return () => {
      disposed = true
      clearTimeout(next)
    }
  }, [key, load, again, nonce])
  const reload = () => setNonce((n) => n + 1)
  return { ...(state.key === key ? state : { key }), reload }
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

/**
 * Stopping or deleting a run cannot be undone, so it takes a second click. `act` resolves with
 * the reason when the server declines.
 */
function ConfirmButton({
  label,
  confirm,
  act,
  onDeclined,
}: {
  label: string
  confirm: string
  act: () => Promise<string | null>
  onDeclined: (reason: string | null) => void
}) {
  const [confirming, setConfirming] = useState(false)
  const [busy, setBusy] = useState(false)
  useEffect(() => {
    if (!confirming) return
    const timer = setTimeout(() => setConfirming(false), 3000)
    return () => clearTimeout(timer)
  }, [confirming])
  const click = async () => {
    if (busy) return
    if (!confirming) {
      onDeclined(null)
      setConfirming(true)
      return
    }
    setConfirming(false)
    setBusy(true)
    try {
      onDeclined(await act())
    } finally {
      setBusy(false)
    }
  }
  return (
    <Button
      variant={confirming ? 'danger' : 'secondary'}
      disabled={busy}
      className={cn('font-normal', !confirming && 'text-danger')}
      onKeyDown={(event) => {
        if (confirming && event.key === 'Escape') {
          event.preventDefault()
          setConfirming(false)
        }
      }}
      onClick={() => void click()}
    >
      {confirming ? confirm : label}
    </Button>
  )
}

function Declined({ reason }: { reason: string | null }) {
  if (!reason) return null
  return (
    <span role="status" className="inline-flex items-center gap-2 text-warn">
      <StatusDot tone="warn" />
      <span>{reason}</span>
    </span>
  )
}

/** The flight going now, in 3D. Each episode is a new session; the live stream follows it. */
function LiveView() {
  const available = useLiveStore((state) => state.available === true)
  const active = useLiveStore((state) => state.active)
  const benchmarkSession = useMissionStore((state) => state.mission.session?.benchmark === true)
  useEffect(() => {
    const live = useLiveStore.getState()
    if (available && !live.active) live.connect()
  }, [available])
  return (
    <div className="overflow-hidden rounded-row">
      {active && benchmarkSession ? (
        <SimulationCamera caption={false} />
      ) : (
        <div className="aspect-[4/3] rounded-dialog bg-card" aria-hidden />
      )}
    </div>
  )
}

/** The run still going: how far it has got, how it is scoring, and what is flying now. */
function LiveRun({ run, open, onStopped }: { run: BenchmarkRun; open?: () => void; onStopped?: () => void }) {
  const [declined, setDeclined] = useState<string | null>(null)
  const [stoppedId, setStoppedId] = useState<string | null>(null)
  const stopping = Boolean(run.cancelRequested) || stoppedId === run.id
  const done = run.total > 0 ? Math.min(1, Math.max(0, run.completed / run.total)) : 0
  return (
    <Group
      label="Running"
      aside={open && <span className="min-w-0 truncate text-xs text-muted-foreground">{runSetup(run)}</span>}
      note={<Declined reason={declined} />}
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
      <div className="space-y-3 px-4 py-3">
        {run.current && (
          <div className="space-y-0.5">
            <p className="text-xs text-muted-foreground">
              Now flying · {categoryLabel(run.current.category)}
              {run.repetitions > 1 && ` · run ${run.current.repetition}`}
            </p>
            <p className="truncate">{run.current.command}</p>
          </div>
        )}
        <LiveView />
      </div>
      <div className="flex flex-wrap items-center justify-between gap-3 px-4 py-3">
        <span className="text-xs text-muted-foreground tabular-nums">{duration(run.elapsedS)}</span>
        <div className="flex items-center gap-2">
          {stopping ? (
            <Button variant="secondary" disabled className="font-normal">
              Stopping…
            </Button>
          ) : (
            <ConfirmButton
              label="Stop"
              confirm="Stop run?"
              act={async () => {
                const reason = await request({ type: 'safety.stop', action: 'land' })
                if (reason === null) {
                  setStoppedId(run.id)
                  onStopped?.()
                }
                return reason
              }}
              onDeclined={setDeclined}
            />
          )}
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

const THINKING: readonly { value: ThinkingEffort; label: string }[] = [
  { value: 'instant', label: 'Instant' },
  { value: 'low', label: 'Low' },
  { value: 'high', label: 'High' },
  { value: 'max', label: 'Max' },
]

const SIZES = [
  { value: 'quick', label: 'Quick check', note: 'The first 3 scenarios, once.' },
  { value: 'full', label: 'Full', note: 'Every scenario 5 times: a long run with many API calls.' },
] as const

type Size = (typeof SIZES)[number]['value']

/** Starts a run. Model and thinking start at the server's own setting. */
function NewRun({
  defaultModel,
  defaultThinking,
  onStarted,
}: {
  defaultModel: string | null
  defaultThinking: ThinkingEffort | null
  onStarted: () => void
}) {
  const sessionModel = useMissionStore((state) => state.mission.session?.model?.id)
  const liveThinking = useLiveStore((state) => state.serverThinking)
  const [model, setModel] = useState<string | null>(null)
  const [thinking, setThinking] = useState<ThinkingEffort | null>(null)
  const [size, setSize] = useState<Size>('quick')
  const [starting, setStarting] = useState(false)
  const [declined, setDeclined] = useState<string | null>(null)
  const serverModel = defaultModel ?? sessionModel
  const models =
    serverModel && !MODELS.some((option) => option.id === serverModel)
      ? [...MODELS, { id: serverModel, name: serverModel, short: serverModel }]
      : MODELS
  const chosenModel = model ?? (serverModel ?? models[0].id)
  const serverThinking = defaultThinking ?? liveThinking
  const chosenThinking =
    thinking ?? (THINKING.some((option) => option.value === serverThinking) ? serverThinking! : 'instant')
  const start = async () => {
    setStarting(true)
    setDeclined(null)
    const reason = await request({ type: 'benchmark.start', size, model: { id: chosenModel }, thinking: chosenThinking })
    setStarting(false)
    setDeclined(reason)
    if (reason === null) onStarted()
  }
  return (
    <Group label="New run" note={<Declined reason={declined} />}>
      <Row label="Model">
        <Segmented
          label="Model"
          value={chosenModel}
          onChange={setModel}
          options={models.map((option) => ({ value: option.id, label: option.short }))}
        />
      </Row>
      <Row label="Thinking">
        <Segmented label="Thinking" value={chosenThinking} onChange={setThinking} options={THINKING} />
      </Row>
      <Row label="Size">
        <Segmented label="Size" value={size} onChange={setSize} options={SIZES} />
      </Row>
      <div className="flex items-center justify-between gap-4 px-4 py-3">
        <span className="min-w-0 text-xs text-muted-foreground">{SIZES.find((option) => option.value === size)?.note}</span>
        <Button className="shrink-0" disabled={starting} onClick={() => void start()}>
          Start
        </Button>
      </div>
    </Group>
  )
}

function RunList() {
  const { value, error, reload } = usePolled('list', loadList, listGoing)
  const active = value?.runs.find((run) => run.id === value.active)
  const finished = value?.runs.filter((run) => run.id !== value.active) ?? []
  return (
    <>
      <Header title="Benchmark" sub="Talk-to-Fly scenarios flown in the simulator and graded from ground truth." />
      {error && <Notice tone="warn">{error}</Notice>}
      {!value && !error && <Skeleton />}
      {active && <LiveRun run={active} open={() => goToBenchmark(active.id)} onStopped={reload} />}
      {value && !active && <NewRun defaultModel={value.model} defaultThinking={value.thinking} onStarted={reload} />}
      {value && finished.length > 0 && (
        <Group label="Runs">
          <ul className="divide-y-[0.5px] divide-border">
            {finished.map((run) => (
              <RunRow key={run.id} run={run} />
            ))}
          </ul>
        </Group>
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
  const panelId = useId()
  const tag = !episode.passed ? 'Failed' : episode.strictPassed ? null : 'Off path'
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
        <div
          id={panelId}
          className="space-y-2.5 pr-4 pb-4 pl-[2.875rem] text-text-secondary motion-safe:animate-in motion-safe:fade-in motion-safe:duration-150"
        >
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

/** A small segmented choice, as in the episode filter; arrow keys move between the options. */
function Segmented<T extends string>({
  label,
  value,
  onChange,
  options,
}: {
  label: string
  value: T
  onChange: (value: T) => void
  options: readonly { value: T; label: string; count?: number }[]
}) {
  return (
    <RadioGroup.Root
      value={value}
      onValueChange={(next) => onChange(next as T)}
      aria-label={label}
      orientation="horizontal"
      className="inline-flex rounded-row bg-muted p-0.5"
    >
      {options.map((option) => (
        <RadioGroup.Item
          key={option.value}
          value={option.value}
          className={cn(
            'inline-flex h-6 items-center gap-1.5 rounded-[8px] px-2.5 text-xs tabular-nums outline-none',
            HOVER_TRANSITION,
            FOCUS_RING,
            'text-muted-foreground hover:text-foreground data-[state=checked]:bg-card data-[state=checked]:text-foreground',
          )}
        >
          <span>{option.label}</span>
          {option.count !== undefined && <span className="text-muted-foreground">{option.count}</span>}
        </RadioGroup.Item>
      ))}
    </RadioGroup.Root>
  )
}

function RunDetail({ id }: { id: string }) {
  const { value, error, reload } = usePolled(id, loadRun, runGoing)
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
      {error && <Notice tone="warn">{error}</Notice>}
      {run.status === 'running' && <LiveRun run={run} onStopped={reload} />}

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
        aside={
          failed.length > 0 && (
            <Segmented
              label="Show episodes"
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
          <p className="px-4 py-4 text-text-secondary">No episodes yet</p>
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
          if (reason === null) goToBenchmark(null, { replace: true })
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
