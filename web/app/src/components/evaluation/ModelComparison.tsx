import { useId, useState } from 'react'
import { categoryLabel, comparedModels, interval, percent, PLANS, sortCategories } from '@/lib/evaluation'
import { modelName } from '@/lib/models'
import { cn } from '@/lib/utils'
import { fetchComparison, fetchModels, type ComparedModel, type Scores } from '@/sources/evaluation'
import { Chevron, Code, Group, Notice, Skeleton } from './parts'
import { ROW } from './rowStyle'
import { RESULTS_MS, usePolled } from './server'

const loadComparison = () => fetchComparison()
const keepReading = () => RESULTS_MS
const loadModels = () => fetchModels()
const once = () => null

/** The name, the three settings side by side, and room for the chevron; every row and its details share it. */
const COLUMNS = 'grid grid-cols-[minmax(0,1fr)_3.5rem_3.5rem_3.5rem_1rem] gap-x-2 sm:grid-cols-[minmax(0,1fr)_6.5rem_6.5rem_6.5rem_1rem] sm:gap-x-3'

const SETTINGS = PLANS.map(({ value, label }) => ({ key: value, label }))

/** A model's results, with what decides how they are shown: a percentage is only for a whole run. */
interface Shown {
  model: ComparedModel
  flights: number
}

const isWhole = ({ model, flights }: Shown, score: Scores | null) => score !== null && !model.quickCheck && score.completed >= flights

function share(shown: Shown, score: Scores | null, passed: number | undefined, total: number | undefined): string {
  if (!score || !total) return '–'
  return isWhole(shown, score) ? percent(passed ?? 0, total) : `${passed ?? 0} / ${total}`
}

function Details(shown: Shown) {
  const { model, flights } = shown
  const values = (show: (score: Scores) => string) => SETTINGS.map(({ key }) => (model[key] ? show(model[key]) : '–'))
  const categories = sortCategories(Object.assign({}, ...SETTINGS.map(({ key }) => model[key]?.byCategory))).map(([name]) => name)
  const whole = SETTINGS.some(({ key }) => isWhole(shown, model[key]))
  const rows = [
    ...categories.map((name) => ({
      label: categoryLabel(name),
      values: values((score) => share(shown, score, score.byCategory[name]?.strictPassed, score.byCategory[name]?.total)),
    })),
    ...(whole ? [{ label: '95% interval', values: values((score) => (isWhole(shown, score) ? interval(score.interval) : '–')) }] : []),
    { label: 'Did what was asked, on any path', values: values((score) => share(shown, score, score.passed, score.completed)) },
    { label: 'Flights', values: values((score) => (model.quickCheck || isWhole(shown, score) ? `${score.completed}` : `${score.completed} of ${flights}`)) },
  ]
  return (
    <dl className="space-y-1.5 px-4 pt-1 pb-4 text-text-secondary tabular-nums motion-safe:animate-in motion-safe:fade-in motion-safe:duration-150">
      {rows.map((row) => (
        <div key={row.label} className={COLUMNS}>
          <dt>{row.label}</dt>
          {SETTINGS.map(({ key, label }, index) => (
            <dd key={key} className="text-right">
              <span className="sr-only">{label}: </span>
              {row.values[index]}
            </dd>
          ))}
        </div>
      ))}
    </dl>
  )
}

function ModelRow({ model, flights }: Shown) {
  const [open, setOpen] = useState(false)
  const panelId = useId()
  const shown = { model, flights }
  const scores = SETTINGS.map(({ key }) => model[key])
  const flown = scores.some((score) => score !== null)
  const note = model.quickCheck ? 'Quick check' : flown && !scores.every((score) => isWhole(shown, score)) ? 'Not finished' : null
  const cells = (
    <>
      <span className="min-w-0 space-y-0.5">
        <span className="block wrap-anywhere">{modelName(model.id)}</span>
        {note && <span className="block text-xs text-muted-foreground">{note}</span>}
      </span>
      {SETTINGS.map(({ key, label }) => (
        <span key={key} className={cn('text-right tabular-nums', !isWhole(shown, model[key]) && 'text-text-secondary')}>
          <span className="sr-only">{label}: </span>
          {share(shown, model[key], model[key]?.strictPassed, model[key]?.completed)}
        </span>
      ))}
    </>
  )
  if (!flown) return <li className={cn(COLUMNS, 'min-h-12 items-center px-4 py-2.5 text-muted-foreground')}>{cells}</li>
  return (
    <li>
      <button
        type="button"
        aria-expanded={open}
        aria-controls={open ? panelId : undefined}
        className={cn(ROW, COLUMNS, 'min-h-12 py-2.5')}
        onClick={() => setOpen((value) => !value)}
      >
        {cells}
        <Chevron open={open} />
      </button>
      {open && (
        <div id={panelId}>
          <Details {...shown} />
        </div>
      )}
    </li>
  )
}

/**
 * Every model as a plain LLM, with context and with the harness, side by side. A row opens to its scores
 * by category. The runs are flown from the command line and may still be going, so it is read again
 * every few seconds.
 */
export function ModelComparison() {
  const { value, error } = usePolled('comparison', loadComparison, keepReading)
  const { value: available } = usePolled('models', loadModels, once)
  if (!value) return error ? <Notice tone="warn">{error}</Notice> : <Skeleton />
  const { flights, differs } = value
  const models = comparedModels(value.models, available ?? [])
  const quick = models.some((model) => model.quickCheck)
  const whole = models.some((model) => SETTINGS.some(({ key }) => isWhole({ model, flights }, model[key])))
  return (
    <>
      {differs.length > 0 && <Notice tone="warn">These runs differ in {differs.join(', ')}, so do not compare them.</Notice>}
      <Group
        label="Flights on the correct path"
        note={
          !whole ? (
            <div className="space-y-2">
              <p>{quick && 'A quick check is only 3 flights. '}To compare the models, run this in the server folder:</p>
              <Code text=".venv/bin/python -m drone_harness.eval models" delimiter="." />
            </div>
          ) : (
            quick && 'A quick check is only 3 flights.'
          )
        }
      >
        <div className={cn(COLUMNS, 'items-end px-4 py-2.5 text-xs text-muted-foreground')} aria-hidden>
          <span />
          {SETTINGS.map(({ key, label }) => (
            <span key={key} className="text-right">
              {label}
            </span>
          ))}
        </div>
        <ul className="divide-y-[0.5px] divide-border">
          {models.map((model) => (
            <ModelRow key={model.id} model={model} flights={flights} />
          ))}
        </ul>
      </Group>
    </>
  )
}
