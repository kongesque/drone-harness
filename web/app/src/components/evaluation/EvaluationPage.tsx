import { useEffect, useRef, useState, type ReactNode } from 'react'
import { Button } from '@/components/ui/button'
import { Segmented } from '@/components/ui/segmented'
import { countsAsScore, percent, runDate, runError, runTitle, runWords, unfinished } from '@/lib/evaluation'
import type { EvaluationTab } from '@/lib/routes'
import { fetchRuns, type EvaluationList, type EvaluationRun } from '@/sources/evaluation'
import { goToEvaluation } from '@/store/navigation'
import { usePageStore } from '@/store/page'
import { FeedbackResults } from './FeedbackResults'
import { LiveRun } from './LiveRun'
import { ModelComparison } from './ModelComparison'
import { NewRun } from './NewRun'
import { Chevron, Declined, Group, Notice } from './parts'
import { ROW } from './rowStyle'
import { RunDetail } from './RunDetail'
import { LIVE_MS, usePolled } from './server'
import { Simulator } from './Simulator'

/**
 * The Evaluation page: the project's two experiments, flown in the simulator and graded from the
 * drone's true path. Models has the simulator on top, where New run starts a run and its flights show
 * in 3D, then every model with the harness and with its first plan only, then the runs started here.
 * Feedback compares the three strategies on the same simulated faults. Both experiments are flown
 * from the command line (docs/evaluation.md). The page only shows on a server started with
 * `--baseline`.
 *
 * It follows the Settings look: small grey labels over grouped cards, one hairline between rows,
 * and colour only where something went wrong. A percentage is only given for a whole run; a few
 * flights are shown as a count, so that a quick check never reads as a result.
 */

function RunRow({ run }: { run: EvaluationRun }) {
  const tone = run.status === 'error' ? 'text-danger' : run.status === 'interrupted' ? 'text-warn' : 'text-muted-foreground'
  return (
    <button type="button" className={ROW} onClick={() => goToEvaluation({ id: run.id })}>
      <span className="min-w-0 flex-1 space-y-0.5">
        <span className="block truncate">{runTitle(run)}</span>
        <span className="block text-xs text-muted-foreground tabular-nums">
          {runDate(run)}
          {run.status !== 'completed' && <span className={tone}>. {unfinished(run)}</span>}
        </span>
      </span>
      {run.completed > 0 && (
        <span className="shrink-0 text-right tabular-nums">
          <span className="sr-only">On the correct path: </span>
          {countsAsScore(run) ? percent(run.strictPassed, run.completed) : `${run.strictPassed} / ${run.completed}`}
        </span>
      )}
      <Chevron />
    </button>
  )
}

const TABS: readonly { value: EvaluationTab; label: string }[] = [
  { value: 'models', label: 'Models' },
  { value: 'feedback', label: 'Feedback' },
]

function Header({ tab, children }: { tab: EvaluationTab; children?: ReactNode }) {
  return (
    <header className="space-y-5">
      <h1 className="text-2xl font-medium">Evaluation</h1>
      <div className="flex min-h-8 items-center justify-between gap-4">
        <Segmented label="Experiment" options={TABS} value={tab} onChange={(next) => goToEvaluation({ tab: next })} />
        {children}
      </div>
    </header>
  )
}

const loadList = () => fetchRuns()
const listGoing = (list: EvaluationList) => (list.active !== null ? LIVE_MS : null)

function Models() {
  const { value, error, reload } = usePolled('list', loadList, listGoing)
  const [creating, setCreating] = useState(false)
  const [declined, setDeclined] = useState<string | null>(null)
  // The list as it was when a run was started; the form stays until the next one has that run.
  const [startedFrom, setStartedFrom] = useState<EvaluationList | null>(null)
  // The run last seen going or starting here: its result stays under the scene when it ends.
  const [followed, setFollowed] = useState<string | null>(null)
  if (startedFrom && value && value !== startedFrom) {
    const latest = value.runs[0]?.id
    if (latest && !startedFrom.runs.some((run) => run.id === latest)) setFollowed(latest)
    setStartedFrom(null)
    setCreating(false)
  }
  const active = value?.runs.find((run) => run.id === value.active)
  if (active && followed !== active.id) setFollowed(active.id)
  const finished = value?.runs.filter((run) => run.id !== value.active) ?? []
  const ended = active || creating ? undefined : finished.find((run) => run.id === followed)
  const toggle = () => {
    setDeclined(null)
    setCreating((open) => !open)
  }
  return (
    <>
      <Header tab="models" />
      {error && <Notice tone="warn">{error}</Notice>}
      <Simulator
        live={active !== undefined}
        words={active && runWords(active)}
        action={
          value &&
          !active &&
          !startedFrom && (
            <Button variant={creating ? 'secondary' : 'primary'} aria-expanded={creating} onClick={toggle}>
              {creating ? 'Cancel' : 'New run'}
            </Button>
          )
        }
        note={
          declined ? (
            <Declined reason={declined} />
          ) : (
            ended?.error && <Notice tone="danger">{`The run stopped. ${runError(ended.error)}`}</Notice>
          )
        }
      >
        {active && (
          <LiveRun
            run={active}
            title={runTitle(active)}
            open={() => goToEvaluation({ id: active.id })}
            onStopped={reload}
            onDeclined={setDeclined}
          />
        )}
        {ended && <RunRow run={ended} />}
        {value && !active && creating && (
          <NewRun
            server={value}
            onStarted={() => {
              setStartedFrom(value)
              reload()
            }}
            onDeclined={setDeclined}
          />
        )}
      </Simulator>
      <ModelComparison />
      {finished.length > 0 && (
        <Group label="Runs from this page">
          <ul className="divide-y-[0.5px] divide-border">
            {finished.map((run) => (
              <li key={run.id}>
                <RunRow run={run} />
              </li>
            ))}
          </ul>
        </Group>
      )}
    </>
  )
}

export function EvaluationPage() {
  const page = usePageStore((state) => state.page)
  const tab = page.kind === 'evaluation' ? page.tab : 'models'
  const id = page.kind === 'evaluation' ? page.id : null
  const scrollRef = useRef<HTMLDivElement>(null)
  useEffect(() => {
    scrollRef.current?.scrollTo(0, 0)
  }, [tab, id])
  return (
    <div ref={scrollRef} className="scrollbar-quiet min-h-0 flex-1 overflow-y-auto px-4 [scrollbar-gutter:stable_both-edges] sm:px-6">
      <div className="mx-auto w-full max-w-[760px] space-y-8 pt-14 pb-24 sm:pt-16">
        {id !== null ? (
          <RunDetail key={id} id={id} />
        ) : tab === 'models' ? (
          <Models />
        ) : (
          <FeedbackResults header={(picker) => <Header tab="feedback">{picker}</Header>} />
        )}
      </div>
    </div>
  )
}
