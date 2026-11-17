import { useState } from 'react'
import { sendCommand } from '@/commands/channel'
import { ChevronDown, ChevronRight } from 'lucide-react'
import { DoneTick } from '@/components/run/StatusIcon'
import { Composer } from '@/components/composer/Composer'
import { PreflightChecklist } from '@/components/preflight/PreflightChecklist'
import { isPreflightReady } from '@/events'
import { PREFLIGHT_REQUIRED } from '@/lib/preflight'
import { cn } from '@/lib/utils'
import { describeFixtures } from '@/sources/fixtures'
import { useMissionStore } from '@/store/mission'
import { openRecording, useLiveStore } from '@/store/live'

/** Once the gate has passed it shrinks to one line, with the checks a click away. */
function PassedSummary() {
  const [open, setOpen] = useState(false)
  return (
    <div className="space-y-3">
      <button
        type="button"
        aria-expanded={open}
        onClick={() => setOpen((value) => !value)}
        className="mx-auto flex items-center gap-2 rounded-row px-2 py-1 text-sm text-text-secondary transition-colors duration-[120ms] ease-out hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
      >
        <DoneTick className="size-4" />
        Pre-flight passed
        <ChevronDown className={cn('size-4 transition-transform duration-200 ease-soft', open && 'rotate-180')} aria-hidden />
      </button>
      {open && <PreflightChecklist />}
    </div>
  )
}

/**
 * Ready-made flights the server flies without the LLM (its presets), so the simulator can be
 * tried with no API key. `scenarioId` names the preset; the instruction is what the thread shows.
 */
const QUICK_FLIGHTS = [
  { id: 'hop', title: 'Take off & land', detail: 'Take off to 1 m, hover 2 s, land' },
  { id: 'forward_back', title: 'Forward & back', detail: 'Take off, fly 1 m forward and back, land' },
  { id: 'square', title: 'Fly a square', detail: 'Take off, fly a 1 m square, land' },
] as const

const ROW =
  'group flex min-h-14 w-full items-center gap-4 px-4 py-2.5 text-left transition-colors duration-[120ms] ease-out hover:bg-accent focus-visible:bg-accent focus-visible:outline-none'

function Chevron() {
  return (
    <ChevronRight
      className="size-4 shrink-0 text-muted-foreground opacity-0 transition-opacity duration-[120ms] ease-out group-hover:opacity-100 group-focus-visible:opacity-100 pointer-coarse:opacity-100"
      aria-hidden
    />
  )
}

function QuickFlights() {
  const [reason, setReason] = useState<string | null>(null)
  const fly = async (id: string, title: string) => {
    const result = await sendCommand({ type: 'run.start', instruction: title, strategy: 'rule_based', scenarioId: id })
    setReason(result && !result.accepted ? (result.reason ?? 'The request was not sent.') : null)
  }
  return (
    <section aria-labelledby="quick-heading" className="space-y-2">
      <h2 id="quick-heading" className="px-1 text-xs text-muted-foreground">
        Quick flights
      </h2>
      <ul className="divide-y-[0.5px] divide-border overflow-hidden rounded-dialog bg-card">
        {QUICK_FLIGHTS.map((flight) => (
          <li key={flight.id}>
            <button type="button" onClick={() => void fly(flight.id, flight.title)} className={ROW}>
              <span className="min-w-0 flex-1">
                <span className="block font-medium">{flight.title}</span>
                <span className="block truncate text-xs text-muted-foreground">{flight.detail}</span>
              </span>
              <Chevron />
            </button>
          </li>
        ))}
      </ul>
      {reason && (
        <p role="status" className="px-1 text-xs text-text-secondary">
          {reason}
        </p>
      )}
    </section>
  )
}

function Start() {
  const scenarios = describeFixtures()
  const live = useLiveStore((state) => state.active)
  const llm = useMissionStore((state) => state.mission.session?.llm)
  const placeholder =
    live && llm === false
      ? 'No LLM key on the server: send a plan, like /dsl tk(1);sq(1);ld;'
      : 'Take off, go up 50 cm, rotate right 90°, then land'

  return (
    <>
      {PREFLIGHT_REQUIRED && <PassedSummary />}
      <h1 className="text-center text-2xl font-medium">What the drone should do?</h1>

      <Composer mode="start" placeholder={placeholder} autoFocus />

      {live && <QuickFlights />}

      <section aria-labelledby="scenarios-heading" className="space-y-2">
        <h2 id="scenarios-heading" className="px-1 text-xs text-muted-foreground">
          {live ? 'Recorded runs (replay, leaves the live session)' : 'Recorded runs'}
        </h2>
        <ul className="divide-y-[0.5px] divide-border overflow-hidden rounded-dialog bg-card">
          {scenarios.map((scenario) => (
            <li key={scenario.name}>
              <button type="button" onClick={() => openRecording(scenario.name, { autoplay: true })} className={ROW}>
                <span className="min-w-0 flex-1">
                  <span className="block font-medium">{scenario.title}</span>
                  <span className="block truncate text-xs text-muted-foreground">{scenario.instruction}</span>
                </span>
                <Chevron />
              </button>
            </li>
          ))}
        </ul>
      </section>
    </>
  )
}

/**
 * The page behind "New mission". First the pre-flight gate (nothing can start until every check
 * has passed, which the checklist itself says); once every check has passed, one
 * instruction box in the middle with the recorded scenarios as quick starts. It sits in the
 * conversation column, vertically centered when there is room and scrolling when there is not.
 * Starting a scenario plays it, and the live session panel opens by itself when the run starts.
 */
export function NewMissionPage() {
  const ready = useMissionStore((state) => !PREFLIGHT_REQUIRED || isPreflightReady(state.mission))

  return (
    <div className="scrollbar-quiet min-h-0 flex-1 overflow-y-auto px-4 [scrollbar-gutter:stable_both-edges] sm:px-6">
      <div className="mx-auto flex min-h-full w-full max-w-[760px] flex-col justify-center gap-8 pt-10 pb-24 motion-safe:animate-in motion-safe:fade-in motion-safe:duration-200">
        {ready ? <Start /> : <PreflightChecklist />}
      </div>
    </div>
  )
}
