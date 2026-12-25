import { useState } from 'react'
import { ChevronDown, ChevronRight } from 'lucide-react'
import { DoneTick } from '@/components/run/StatusIcon'
import { Composer } from '@/components/composer/Composer'
import { PreflightChecklist } from '@/components/preflight/PreflightChecklist'
import { FOCUS_RING, HOVER_TRANSITION, ROWS } from '@/components/ui/surface'
import { isPreflightReady } from '@/events'
import { PREFLIGHT_REQUIRED } from '@/lib/preflight'
import { cn } from '@/lib/utils'
import { useMissionStore } from '@/store/mission'
import { useReason } from '@/hooks/useReason'
import { startRun, useLiveStore } from '@/store/live'
import { StartNotice } from './StartNotice'

/** Once the gate has passed it shrinks to one line, with the checks a click away. */
function PassedSummary() {
  const [open, setOpen] = useState(false)
  return (
    <div className="space-y-3">
      <button
        type="button"
        aria-expanded={open}
        onClick={() => setOpen((value) => !value)}
        className={cn(
          'mx-auto flex h-8 items-center gap-2 rounded-row px-3 text-sm text-text-secondary hover:bg-accent hover:text-foreground',
          HOVER_TRANSITION,
          FOCUS_RING,
        )}
      >
        <DoneTick className="size-4" />
        Pre-flight passed
        <ChevronDown className={cn('size-4 transition-transform duration-200 ease-soft motion-reduce:transition-none', open && 'rotate-180')} aria-hidden />
      </button>
      {open && <PreflightChecklist />}
    </div>
  )
}

/**
 * Three ready prompts for a demo, simple, medium and complex, each a job people really give a
 * small indoor drone. Each is sent exactly as if it were typed: the LLM plans it, the safety layer
 * checks it, and the agent verifies each step, so nothing here is canned.
 * - Look around (simple): climb and turn a full circle, to see the room from height,
 * - Sweep and return (medium): a pass over a strip and back, then the flight home from where it
 *   ended,
 * - Inspect the corners (complex): a 2 m square with a stop at each corner, a loop of move, hover
 *   and turn that the agent verifies on every lap.
 */
const QUICK_FLIGHTS = [
  {
    id: 'look-around',
    title: 'Look around',
    prompt: 'Take off to 1.5 meters, turn a full circle to look around, then land.',
  },
  {
    id: 'sweep-and-return',
    title: 'Sweep and return',
    prompt: 'Fly forward 2 meters, move right 0.5 meters, fly back 2 meters, then return home and land.',
  },
  {
    id: 'inspect-corners',
    title: 'Inspect the corners',
    prompt: 'Fly a 2 meter square at 1.5 meters, stopping for 2 seconds at each corner, then land.',
  },
] as const

/** The clear hairline puts its text exactly under the message box's, which has a visible one. */
const ROW = cn(
  'group flex min-h-14 w-full items-center gap-4 border-[0.5px] border-transparent px-4 py-2.5 text-left hover:bg-accent focus-visible:bg-accent focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring focus-visible:outline-none disabled:pointer-events-none',
  HOVER_TRANSITION,
)

/** The lines above and below a highlighted row step aside, so they do not cut into its fill. */
const NO_LINES_AT_FILL =
  '[&>:has(:hover,:focus-visible)]:before:opacity-0 [&>:has(:hover,:focus-visible)+*]:before:opacity-0'

function Chevron() {
  return (
    <ChevronRight
      className="size-4 shrink-0 text-muted-foreground opacity-0 transition-opacity duration-[120ms] ease-out group-hover:opacity-100 group-focus-visible:opacity-100 pointer-coarse:opacity-100"
      aria-hidden
    />
  )
}

function QuickFlights() {
  const [reason, setReason] = useReason()
  // Shown from the first frame when a server answered; usable once its stream is connected
  // (a moment later), so the page never grows and jumps when they appear.
  const live = useLiveStore((state) => state.active)
  // The same request the message box sends for a typed instruction.
  const fly = async (prompt: string) => setReason(await startRun(prompt))
  return (
    <section aria-labelledby="quick-heading" className="space-y-2">
      <h2 id="quick-heading" className="border-[0.5px] border-transparent px-4 text-xs text-muted-foreground">
        Quick flights
      </h2>
      <ul className={cn('overflow-hidden rounded-dialog bg-card', ROWS, NO_LINES_AT_FILL)}>
        {QUICK_FLIGHTS.map((flight) => (
          <li key={flight.id}>
            <button type="button" disabled={!live} onClick={() => void fly(flight.prompt)} className={ROW}>
              <span className="min-w-0 flex-1">
                <span className="block font-medium">{flight.title}</span>
                {/* The prompt itself, word for word: what the LLM will be asked. */}
                <span className="line-clamp-2 text-xs text-muted-foreground">{flight.prompt}</span>
              </span>
              <Chevron />
            </button>
          </li>
        ))}
      </ul>
      {reason && (
        <p role="status" className="border-[0.5px] border-transparent px-4 text-xs text-text-secondary">
          {reason}
        </p>
      )}
    </section>
  )
}

function Start() {
  const available = useLiveStore((state) => state.available === true)
  const offline = useLiveStore((state) => state.available === false)

  return (
    <>
      {PREFLIGHT_REQUIRED && <PassedSummary />}
      <h1 className="text-center text-2xl font-medium text-balance max-sm:text-[1.5rem] max-sm:leading-8">What should the drone do?</h1>

      {/* The line under the box keeps its height when empty, so choosing Drone moves nothing;
          the negative margin takes that height back out of the gap below. */}
      <div className="-mb-4 space-y-1">
        <Composer mode="start" placeholder="Take off, go up 50 cm, rotate right 90°, then land" autoFocus />
        <div className="flex min-h-7 items-center justify-center gap-1 text-center text-xs text-muted-foreground">
          {offline ? (
            <p aria-live="polite" className="flex items-start gap-2 text-left text-text-secondary">
              <span className="mt-[5px] size-2 shrink-0 rounded-full bg-danger" aria-hidden />
              The flight server is not running. Start it, then reload this page.
            </p>
          ) : (
            <StartNotice />
          )}
        </div>
      </div>

      {available && <QuickFlights />}
    </>
  )
}

/**
 * The page behind "New mission". First the pre-flight gate (nothing can start until every check
 * has passed, which the checklist itself says); once every check has passed, one
 * instruction box in the middle, with the quick flights under it when live. It sits in the
 * conversation column, vertically centered when there is room and scrolling when there is not. The
 * live session panel opens by itself when a run starts.
 */
export function NewMissionPage() {
  const ready = useMissionStore((state) => !PREFLIGHT_REQUIRED || isPreflightReady(state.mission))

  return (
    <div className="scrollbar-quiet min-h-0 flex-1 overflow-y-auto sm:pointer-fine:[scrollbar-gutter:stable_both-edges]">
      <div className="mx-auto flex min-h-full w-full max-w-[760px] flex-col justify-center gap-8 px-4 py-12 sm:px-6">
        {ready ? <Start /> : <PreflightChecklist />}
      </div>
    </div>
  )
}
