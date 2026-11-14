import { Drone } from 'lucide-react'

/**
 * The drone camera preview: a quiet 4:3 surface with a disc, one line of status, and a caption
 * underneath. The viewport is 4:3 like the Tello's 960 x 720 stream, so real video will not shift
 * the layout. There is no switch: whether video runs is the backend's decision, because video
 * adds traffic to the same 2.4 GHz link that carries commands and telemetry and could skew the
 * delay and loss results. Nothing is streamed yet, so it says "Connecting…" and stays there.
 */
export function DroneCamera() {
  return (
    <section aria-label="Drone camera">
      <div className="grid aspect-[4/3] place-items-center rounded-dialog bg-card">
        <div className="flex flex-col items-center gap-3">
          <span className="grid size-12 place-items-center rounded-full bg-muted-foreground text-card" aria-hidden>
            <Drone className="size-6" />
          </span>
          <p role="status" className="text-sm text-shimmer">
            Connecting…
          </p>
        </div>
      </div>
      <p className="mt-2 text-center text-sm text-muted-foreground">Drone camera</p>
    </section>
  )
}
