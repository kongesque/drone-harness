import { Suspense, lazy, useCallback, useEffect, useState } from 'react'
import { Drone } from 'lucide-react'
import { loadTelloModel } from '@/lib/telloModel'
import { cn } from '@/lib/utils'
import { useLayoutStore } from '@/store/layout'
import { useMissionStore } from '@/store/mission'

/** Three.js and the view load on demand, as their own chunk. */
const SimulationView = lazy(() => import('./SimulationView'))

/** The quiet surface the box shows when there is nothing to draw: a disc and one line of status. */
function Placeholder({ text, quiet = false, still = false }: { text: string; quiet?: boolean; still?: boolean }) {
  return (
    <div className="grid size-full place-items-center">
      <div className="flex flex-col items-center gap-3">
        <span className="grid size-12 place-items-center rounded-full bg-muted-foreground text-card" aria-hidden>
          <Drone className="size-6" />
        </span>
        <p role="status" className={quiet ? 'sr-only' : still ? 'text-sm text-muted-foreground' : 'text-sm text-shimmer'}>
          {text}
        </p>
      </div>
    </div>
  )
}

const CAPTION = {
  sim: 'Simulated TT',
  real: 'RoboMaster TT',
} as const

/**
 * A real flight shown without the drone (an earlier mission): there is no picture, and a simulated
 * scene would pass for the flight, so the box says so, in the camera's shape.
 */
function RecordedFlight() {
  return (
    <section aria-label="Drone camera">
      <div className="aspect-[4/3] overflow-hidden rounded-dialog bg-card">
        <Placeholder text="Disconnected" still />
      </div>
      <p className="mt-2 text-center text-xs text-muted-foreground">Drone Camera</p>
    </section>
  )
}

/**
 * The panel's picture without a live camera: the 3D view for a simulated flight. A real one gets a note
 * in the camera's place, and nothing at all with "Show live camera" off.
 */
export function DroneCamera() {
  const mode = useMissionStore((state) => state.mission.session?.mode)
  const showLiveCamera = useLayoutStore((state) => state.showLiveCamera)
  if (mode !== 'real') return <SimulationCamera />
  return showLiveCamera ? <RecordedFlight /> : null
}

/** The 3D view follows a simulated flight. The Evaluation page shows it in a shape of its own, without the caption. */
export function SimulationCamera({ caption = true, className }: { caption?: boolean; className?: string }) {
  const mode = useMissionStore((state) => state.mission.session?.mode)
  const [webglFailed, setWebglFailed] = useState(false)
  const onUnavailable = useCallback(() => setWebglFailed(true), [])
  // Start the large model download now, alongside the 3D view's code, not after it. Errors are
  // handled where the model is used.
  useEffect(() => {
    loadTelloModel().catch(() => {})
  }, [])

  return (
    <section aria-label="Drone in 3D">
      <div className={cn('aspect-[4/3] overflow-hidden rounded-dialog bg-card', className)}>
        {webglFailed ? (
          <div className="size-full" onDoubleClick={mode === 'sim' ? () => setWebglFailed(false) : undefined}>
            <Placeholder text={mode === 'sim' ? '3D view unavailable in this browser. Double-click to retry.' : '3D view unavailable in this browser'} quiet={mode === 'sim'} />
          </div>
        ) : (
          // While the code and model load the box is just its quiet surface; the scene fades in
          // with the drone in it (SimulationView), so nothing stands in for a moment and swaps.
          <Suspense fallback={<p role="status" className="sr-only">Loading the 3D view…</p>}>
            <SimulationView key={mode} onUnavailable={onUnavailable} simulator={mode === 'sim'} />
          </Suspense>
        )}
      </div>
      {caption && <p className="mt-2 text-center text-xs text-muted-foreground">{mode ? CAPTION[mode] : 'No drone'}</p>}
    </section>
  )
}
