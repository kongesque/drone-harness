import { Suspense, lazy, useCallback, useEffect, useState } from 'react'
import { Drone } from 'lucide-react'
import { loadTelloModel } from '@/lib/telloModel'
import { useMissionStore } from '@/store/mission'

/** Three.js and the view load on demand, as their own chunk. */
const SimulationView = lazy(() => import('./SimulationView'))

/** The quiet surface the box shows when there is nothing to draw: a disc and one line of status. */
function Placeholder({ text, quiet = false }: { text: string; quiet?: boolean }) {
  return (
    <div className="grid size-full place-items-center">
      <div className="flex flex-col items-center gap-3">
        <span className="grid size-12 place-items-center rounded-full bg-muted-foreground text-card" aria-hidden>
          <Drone className="size-6" />
        </span>
        <p role="status" className={quiet ? 'sr-only' : 'text-sm text-shimmer'}>
          {text}
        </p>
      </div>
    </div>
  )
}

const CAPTION = {
  sim: 'Tello SDK 3.0 · Simulated TT',
  real: 'Tello SDK 3.0 · Real drone',
} as const

/**
 * The drone in 3D (SimulationView): a 4:3 box, flown from the run's telemetry, in every mode.
 * There is no camera preview; video would add traffic to the 2.4 GHz link that carries commands
 * and telemetry and could skew the delay and loss results. Without WebGL the box says so.
 */
export function DroneCamera() {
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
      <div className="aspect-[4/3] overflow-hidden rounded-dialog bg-card">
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
      <p className="mt-2 text-center text-xs text-muted-foreground">{mode ? CAPTION[mode] : 'Tello SDK 3.0'}</p>
    </section>
  )
}
