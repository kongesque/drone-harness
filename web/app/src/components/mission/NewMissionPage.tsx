import { useState } from 'react'
import { sendCommand } from '@/commands/channel'
import { ChevronDown, ChevronRight } from 'lucide-react'
import { DoneTick } from '@/components/run/StatusIcon'
import { Composer } from '@/components/composer/Composer'
import { PreflightChecklist } from '@/components/preflight/PreflightChecklist'
import { isPreflightReady } from '@/events'
import { FLIGHT_MODE_HINT } from '@/lib/flightMode'
import { PREFLIGHT_REQUIRED } from '@/lib/preflight'
import { cn } from '@/lib/utils'
import { useMissionStore } from '@/store/mission'
import { useLayoutStore } from '@/store/layout'
import { useLiveStore } from '@/store/live'

/** Once the gate has passed it shrinks to one line, with the checks a click away. */
function PassedSummary() {
  const [open, setOpen] = useState(false)
  return (
    <div className="space-y-3">
      <button
        type="button"
        aria-expanded={open}
        onClick={() => setOpen((value) => !value)}
        className="mx-auto flex h-8 items-center gap-2 rounded-row px-3 text-sm text-text-secondary transition-colors duration-[120ms] ease-out hover:bg-accent hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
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
 * Three ready prompts for a demo, in the order that tells the project's story. Each is sent exactly
 * as if it were typed: the LLM plans it, the safety layer checks it, and the agent verifies each
 * step, so nothing here is canned.
 * - Turn right: short, and the agent's check is visible at once (the yaw it read against 90°),
 * - Square, climb and home: one long plan, a named manoeuvre, a climb, a turn, a hover and the
 *   flight home, verified step by step,
 * - Beyond the ceiling: asks for more height than the flight area allows, so the agent stops and
 *   asks instead of flying, which shows the safety limit and the question card.
 */
const QUICK_FLIGHTS = [
  {
    id: 'turn-right',
    title: 'Turn right',
    prompt: 'Take off to 1 meter, turn right 90 degrees, then land.',
  },
  {
    id: 'square-climb-home',
    title: 'Square, climb and home',
    prompt:
      'Take off to 1 meter, fly a 1 meter square, climb to 2 meters, fly forward 1.5 meters, turn around, hover for 3 seconds, then return home and land.',
  },
  {
    id: 'beyond-the-ceiling',
    title: 'Beyond the ceiling',
    prompt: 'Take off, climb to 4 meters, turn right 90 degrees, then land.',
  },
] as const

const ROW =
  'group flex min-h-14 w-full items-center gap-4 px-4 py-2.5 text-left transition-colors duration-[120ms] ease-out hover:bg-accent focus-visible:bg-accent focus-visible:outline-none disabled:pointer-events-none'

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
  // Shown from the first frame when a server answered; usable once its stream is connected
  // (a moment later), so the page never grows and jumps when they appear.
  const live = useLiveStore((state) => state.active)
  const flightMode = useLayoutStore((state) => state.flightMode)
  // The same request the message box sends for a typed instruction, with its flight mode.
  const fly = async (prompt: string) => {
    const result = await sendCommand({
      type: 'run.start',
      instruction: prompt,
      strategy: 'llm_replan',
      mode: flightMode,
    })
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
            <button type="button" disabled={!live} onClick={() => void fly(flight.prompt)} className={ROW}>
              <span className="min-w-0 flex-1">
                <span className="block font-medium">{flight.title}</span>
                {/* The prompt itself, word for word: what the LLM will be asked. */}
                <span className="block truncate text-xs text-muted-foreground">{flight.prompt}</span>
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
  const available = useLiveStore((state) => state.available === true)
  const offline = useLiveStore((state) => state.available === false)
  const flightMode = useLayoutStore((state) => state.flightMode)

  return (
    <>
      {PREFLIGHT_REQUIRED && <PassedSummary />}
      <h1 className="text-center text-2xl font-medium">What the drone should do?</h1>

      <div className="space-y-2">
        <Composer mode="start" placeholder="Take off, go up 50 cm, rotate right 90°, then land" autoFocus />
        <p className="text-center text-xs text-muted-foreground" aria-live="polite">
          {offline ? 'The flight server is not running. Start it, then reload this page.' : FLIGHT_MODE_HINT[flightMode]}
        </p>
      </div>

      {available && <QuickFlights />}

    </>
  )
}

/**
 * The page behind "New mission". First the pre-flight gate (nothing can start until every check
 * has passed, which the checklist itself says); once every check has passed, one
 * instruction box in the middle, with the flight server's quick flights under it when live.
 * Recorded runs are in the sidebar, not here. It sits in the conversation column, vertically
 * centered when there is room and scrolling when there is not. The live session panel opens by
 * itself when a run starts.
 */
export function NewMissionPage() {
  const ready = useMissionStore((state) => !PREFLIGHT_REQUIRED || isPreflightReady(state.mission))

  return (
    <div className="scrollbar-quiet min-h-0 flex-1 overflow-y-auto px-4 [scrollbar-gutter:stable_both-edges] sm:px-6">
      <div className="mx-auto flex min-h-full w-full max-w-[760px] flex-col justify-center gap-8 pt-10 pb-24">
        {ready ? <Start /> : <PreflightChecklist />}
      </div>
    </div>
  )
}
