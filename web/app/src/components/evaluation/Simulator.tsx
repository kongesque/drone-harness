import { useEffect, type ReactNode } from 'react'
import { SimulationCamera } from '@/components/state/DroneCamera'
import { cn } from '@/lib/utils'
import { useLiveStore } from '@/store/live'
import { useMissionStore } from '@/store/mission'

/** Words where the drone would be, or under it. */
function Words({ children, className }: { children: ReactNode; className?: string }) {
  return (
    <p role="status" className={cn('pointer-events-none absolute inset-x-0 px-4 text-center text-text-secondary', className)}>
      {children}
    </p>
  )
}

/**
 * The simulator's drone in 3D: on its pad with no run going, and the flight while one goes. Each
 * flight is a new session and the live stream follows it, so the view stays as it is throughout.
 *
 * The view keeps one size and this box shows a low strip of it, growing to 16:9 when `live`. So
 * starting a run only uncovers more of the picture: nothing is drawn again or resized. It is a
 * little larger than the box, which brings the drone closer.
 */
function Scene({ live, words, children }: { live: boolean; words?: string; children?: ReactNode }) {
  const available = useLiveStore((state) => state.available)
  const active = useLiveStore((state) => state.active)
  const simulated = useMissionStore((state) => state.mission.session?.mode === 'sim')
  // The words come from a poll; a flight on the stream is sooner, and ends them.
  const flying = useMissionStore((state) => state.mission.session?.benchmark === true && state.mission.runOrder.length > 0)
  useEffect(() => {
    const store = useLiveStore.getState()
    if (available && !store.active) store.connect()
  }, [available])
  const shown = active && simulated
  return (
    <div className="@container">
      <div
        className={cn(
          'relative overflow-hidden transition-[height] duration-500 ease-soft motion-reduce:transition-none',
          live ? 'h-[56.25cqw]' : 'h-[min(15rem,56.25cqw)]',
        )}
      >
        {shown ? (
          <div className="absolute top-1/2 left-1/2 w-[130%] -translate-1/2">
            <SimulationCamera caption={false} className="aspect-video rounded-none" />
          </div>
        ) : (
          <Words className="top-1/2 -translate-y-1/2 appear-late">
            {available === false ? 'The flight server does not answer.' : 'Opening the simulator…'}
          </Words>
        )}
        {shown && words && !flying && <Words className="bottom-5">{words}</Words>}
        {children}
      </div>
    </div>
  )
}

/** One card: the simulator, and under it the run going or the form that starts one. */
export function Simulator({
  live,
  words,
  action,
  note,
  children,
}: {
  live: boolean
  words?: string
  /** A button in the corner of the scene. */
  action?: ReactNode
  note?: ReactNode
  children?: ReactNode
}) {
  return (
    <section aria-label="Simulator" className="space-y-2">
      <div className="divide-y-[0.5px] divide-border overflow-hidden rounded-dialog bg-card">
        <Scene live={live} words={words}>
          {action && <div className="absolute right-3 bottom-3">{action}</div>}
        </Scene>
        {children}
      </div>
      {note && <div className="px-1 text-xs text-muted-foreground">{note}</div>}
    </section>
  )
}
