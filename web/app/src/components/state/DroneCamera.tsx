import { Suspense, lazy, useCallback, useState } from 'react'
import { Drone } from 'lucide-react'
import { useMissionStore } from '@/store/mission'

/** Three.js and the view load on demand, as their own chunk, and only in SIM mode. */
const SimulationView = lazy(() => import('./SimulationView'))

/** The quiet surface the box shows when there is nothing to draw: a disc and one line of status. */
function Placeholder({ text }: { text: string }) {
  return (
    <div className="grid size-full place-items-center">
      <div className="flex flex-col items-center gap-3">
        <span className="grid size-12 place-items-center rounded-full bg-muted-foreground text-card" aria-hidden>
          <Drone className="size-6" />
        </span>
        <p role="status" className="text-sm text-shimmer">
          {text}
        </p>
      </div>
    </div>
  )
}

/**
 * The drone camera preview: a 4:3 surface with a caption underneath. The viewport is 4:3 like the
 * Tello's 960 x 720 stream, so real video will not shift the layout.
 *
 * In SIM mode it shows the simulated TT in 3D (SimulationView), flying from the run's telemetry.
 * With a real drone it is the camera preview. There is no switch: whether video runs is the
 * backend's decision, because video adds traffic to the same 2.4 GHz link that carries commands
 * and telemetry and could skew the delay and loss results. Nothing is streamed yet, so the real
 * camera says "Connecting…" and stays there. If WebGL is unavailable the simulation falls back to
 * the same placeholder.
 */
export function DroneCamera() {
  const mode = useMissionStore((state) => state.mission.session?.mode)
  const [webglFailed, setWebglFailed] = useState(false)
  const onUnavailable = useCallback(() => setWebglFailed(true), [])
  const simulated = mode === 'sim'

  return (
    <section aria-label={simulated ? 'Simulated drone' : 'Drone camera'}>
      <div className="aspect-[4/3] overflow-hidden rounded-dialog bg-card">
        {simulated && !webglFailed ? (
          <Suspense fallback={<Placeholder text="Loading the simulation…" />}>
            <SimulationView onUnavailable={onUnavailable} />
          </Suspense>
        ) : (
          <Placeholder text={simulated ? '3D view unavailable in this browser' : 'Connecting…'} />
        )}
      </div>
      <p className="mt-2 text-center text-sm text-muted-foreground">
        {simulated ? 'Tello SDK 3.0 · Simulated TT' : 'Drone camera'}
      </p>
    </section>
  )
}
