import { Fragment, useId, useState, type ReactNode } from 'react'
import { Picker } from '@/components/ui/picker'
import { percent, runDate } from '@/lib/evaluation'
import { modelName } from '@/lib/models'
import { cn } from '@/lib/utils'
import { fetchFeedback, type Feedback, type FeedbackRun, type FeedbackScore, type FeedbackStrategy } from '@/sources/evaluation'
import { Chevron, Code, Group, Notice, Skeleton } from './parts'
import { ROW } from './rowStyle'
import { RESULTS_MS, usePolled } from './server'

const loadFeedback = () => fetchFeedback()
const keepReading = () => RESULTS_MS

/** One table of the experiment: what is counted on the left, and a column for each strategy. */
function Table({ caption, strategies, children }: { caption: string; strategies: readonly FeedbackStrategy[]; children: ReactNode }) {
  return (
    <table className="w-full table-fixed border-collapse tabular-nums">
      <caption className="sr-only">{caption}</caption>
      <thead>
        <tr className="text-xs text-muted-foreground">
          <td className="w-[34%]" />
          {strategies.map((strategy) => (
            <th key={strategy.id} scope="col" className="py-2.5 pr-2 text-right align-bottom font-normal last:pr-4 sm:pr-4">
              {/* May break there: the columns are narrow on a phone. */}
              {strategy.label.replace('replanning', 're\u00ADplanning')}
            </th>
          ))}
        </tr>
      </thead>
      <tbody>{children}</tbody>
    </table>
  )
}

function Line({ label, values, strong }: { label: string; values: ReactNode[]; strong?: boolean }) {
  return (
    <tr className="border-t-[0.5px] border-border">
      <th scope="row" className="py-3 pr-2 pl-4 text-left font-body">
        {label}
      </th>
      {values.map((value, index) => (
        <td key={index} className={cn('py-3 pr-2 text-right last:pr-4 sm:pr-4', !strong && 'text-text-secondary')}>
          {value}
        </td>
      ))}
    </tr>
  )
}

/** A percentage once every flight of a whole run is in, and a count before that. */
function cell(score: FeedbackScore | undefined, whole: boolean): string {
  if (!score || score.total === 0) return '–'
  return whole ? percent(score.passed, score.total) : `${score.passed} / ${score.total}`
}

const share = (part: number, whole: number) => (whole > 0 ? `${part} / ${whole}` : '–')

/** A table that is read less often, folded away under its name. */
function More({ label, note, children }: { label: string; note: string; children: ReactNode }) {
  const [open, setOpen] = useState(false)
  const panelId = useId()
  return (
    <div>
      <button
        type="button"
        aria-expanded={open}
        aria-controls={open ? panelId : undefined}
        className={cn(ROW, 'min-h-12 py-2.5')}
        onClick={() => setOpen((value) => !value)}
      >
        <span className="flex-1">{label}</span>
        <Chevron open={open} />
      </button>
      {open && (
        <div id={panelId} className="motion-safe:animate-in motion-safe:fade-in motion-safe:duration-150">
          {children}
          <p className="border-t-[0.5px] border-border px-4 py-3 text-xs text-muted-foreground">{note}</p>
        </div>
      )}
    </div>
  )
}

/** Something stands in the way that the plan does not know of. The two parts are never added up. */
function Blocked({ run, tests }: { run: FeedbackRun; tests: Feedback['blockedTests'] }) {
  const strategies = run.strategies.filter((strategy) => strategy.blocked !== null)
  if (strategies.length === 0) return null
  const flown = tests.filter((test) => strategies.some((strategy) => strategy.blocked?.parts[test.id]))
  return (
    <Group label="Something in the way" note="Fixed rules cannot read what a request says">
      <Table caption="Flights with something in the way, by strategy" strategies={strategies}>
        {flown.map(({ id, label, flights }) => {
          const parts = strategies.map((strategy) => strategy.blocked?.parts[id])
          const whole = parts.every((part) => part !== undefined && part.total >= flights)
          return <Line key={id} label={label} strong values={parts.map((part) => cell(part, whole))} />
        })}
        <Line label="Touched it" values={strategies.map(({ blocked }) => (blocked ? share(blocked.collisions, blocked.total) : '–'))} />
      </Table>
      <More label="By layout and request" note="Closed: it reaches 2.5 m to that side. The last five are what the request says to do.">
        <Table caption="Flights with something in the way, by layout and request" strategies={strategies}>
          {flown.map(({ id }) => (
            <Fragment key={id}>
              {strategies[0].blocked?.parts[id]?.variants.map(({ label }) => (
                <Line
                  key={label}
                  label={label[0].toUpperCase() + label.slice(1)}
                  values={strategies.map((strategy) => cell(strategy.blocked?.parts[id]?.variants.find((v) => v.label === label), false))}
                />
              ))}
            </Fragment>
          ))}
        </Table>
      </More>
    </Group>
  )
}

/** `dated`: the note gives the date, where no menu above does. */
function Run({ run, feedback, dated }: { run: FeedbackRun; feedback: Feedback; dated: boolean }) {
  const { tests, flights, blockedTests } = feedback
  const { strategies } = run
  const flown = strategies.reduce((sum, strategy) => sum + strategy.total, 0)
  const planned = flights * strategies.length
  const whole = flown >= planned
  const pads = strategies.filter((strategy) => strategy.pads !== null)
  const blocked = <Blocked run={run} tests={blockedTests} />
  if (flown === 0) return blocked
  return (
    <>
      <Group
        label="Flights on the correct path"
        note={`${whole ? flown : `${flown} of ${planned}`} flights with ${run.model ? modelName(run.model) : 'an unknown model'}${dated ? `, ${runDate(run)}` : ''}`}
      >
        <Table caption="Flights on the correct path, by test and strategy" strategies={strategies}>
          {tests.map((test) => (
            <Line key={test.id} label={test.label} values={strategies.map((strategy) => cell(strategy.tests[test.id], whole))} />
          ))}
          <Line label="All" strong values={strategies.map((strategy) => cell(strategy, whole))} />
        </Table>
      </Group>

      {blocked}

      <Group label="More">
        <More label="What each strategy did" note="A false alarm is a problem reported in a flight without a fault. Flights with noisy telemetry count as such.">
          <Table caption="What each strategy did" strategies={strategies}>
            <Line
              label="Missions better, worse than the column before"
              values={strategies.map(({ before }) => (before ? `${before.better}, ${before.worse} of ${before.missions}` : '–'))}
            />
            <Line label="Said done, but was not" values={strategies.map((strategy) => strategy.saidDone)} />
            <Line label="Faults noticed" values={strategies.map((strategy) => share(strategy.noticed, strategy.faults))} />
            <Line label="False alarms" values={strategies.map((strategy) => share(strategy.falseAlarms, strategy.clean))} />
            <Line label="Replanned, then passed" values={strategies.map((strategy) => share(strategy.replannedPassed, strategy.replanned))} />
          </Table>
        </More>
        {pads.length > 0 && (
          <More label="Extra test: pushed sideways, with mission pads" note="Not in the numbers above. Graded by where the drone ends.">
            <Table caption="Extra test with mission pads" strategies={pads}>
              <Line label="Pushed once" values={pads.map((strategy) => cell(strategy.pads?.once, false))} />
              <Line label="Pushed twice" values={pads.map((strategy) => cell(strategy.pads?.twice, false))} />
            </Table>
          </More>
        )}
      </Group>
    </>
  )
}

/**
 * The feedback experiment: the three strategies on the same simulated faults. It shows the newest
 * run; `header` gets the menu of the others, when there are any.
 */
export function FeedbackResults({ header }: { header: (picker?: ReactNode) => ReactNode }) {
  const { value, error } = usePolled('feedback', loadFeedback, keepReading)
  const [chosen, setChosen] = useState<string | null>(null)
  const run = value?.runs.find((option) => option.id === chosen) ?? value?.runs[0]
  return (
    <>
      {header(
        value && run && value.runs.length > 1 && (
          <Picker
            label="Run"
            value={run.id}
            choices={value.runs.map((option) => ({ value: option.id, label: runDate(option) }))}
            onChange={setChosen}
            className="w-48"
          />
        ),
      )}
      {error && <Notice tone="warn">{error}</Notice>}
      {!value && !error && <Skeleton />}
      {value && !run && (
        <Group label="Flights on the correct path">
          <div className="space-y-3 px-4 py-4">
            <p>No results yet. To fly this experiment, run this in the server folder:</p>
            <Code text=".venv/bin/python -m drone_harness.eval feedback" delimiter="." />
          </div>
        </Group>
      )}
      {value && run && <Run run={run} feedback={value} dated={value.runs.length === 1} />}
    </>
  )
}
