import { useState } from 'react'
import { sendCommand } from '@/commands/channel'
import { ChevronDown, ChevronRight, Video } from 'lucide-react'
import { DoneTick } from '@/components/run/StatusIcon'
import { Composer } from '@/components/composer/Composer'
import { PreflightChecklist } from '@/components/preflight/PreflightChecklist'
import { Button } from '@/components/ui/button'
import { isPreflightReady } from '@/events'
import { FLIGHT_MODE_HINT } from '@/lib/flightMode'
import { PREFLIGHT_REQUIRED } from '@/lib/preflight'
import { cn } from '@/lib/utils'
import { useMissionStore } from '@/store/mission'
import { useLayoutStore } from '@/store/layout'
import { useLiveStore } from '@/store/live'
import { TestDroneConnection } from './TestDroneConnection'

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
  const cameraOpen = useLayoutStore((state) => state.rightOpen)
  const toggleCamera = useLayoutStore((state) => state.toggleRight)

  return (
    <>
      {PREFLIGHT_REQUIRED && <PassedSummary />}
      <h1 className="text-center text-2xl font-medium">What the drone should do?</h1>

      <div className="space-y-2">
        <Composer mode="start" placeholder="Take off, go up 50 cm, rotate right 90°, then land" autoFocus />
        <div className="flex flex-wrap items-center justify-center gap-x-2 gap-y-1">
          <p className="text-center text-xs text-muted-foreground" aria-live="polite">
            {offline ? 'The flight server is not running. Start it, then reload this page.' : FLIGHT_MODE_HINT[flightMode]}
          </p>
          <TestDroneConnection />
          <Button
            variant="ghost"
            className="h-7 px-2 text-xs"
            aria-controls="drone-session-panel"
            aria-expanded={cameraOpen}
            onClick={toggleCamera}
          >
            <Video className="size-3.5" aria-hidden />
            Camera
          </Button>
        </div>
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
