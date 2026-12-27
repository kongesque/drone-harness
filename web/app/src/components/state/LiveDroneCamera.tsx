import { CAMERA_PATH, useCameraFeed } from '@/hooks/useCameraFeed'
import { cn } from '@/lib/utils'
import { Placeholder } from './DroneCamera'
import { SightBox } from './SightBox'

/**
 * The live view from the real drone's camera, polled as JPEG frames. Give `unavailable` a reason
 * (for example the drone is not connected) to stop asking the server and say it instead.
 */
export function LiveDroneCamera({
  endpoint = CAMERA_PATH,
  showCaption = true,
  unavailable,
}: {
  endpoint?: string
  showCaption?: boolean
  unavailable?: string
}) {
  const { src, sights, stalled, error, simulator } = useCameraFeed(endpoint, { unavailable })

  return (
    <section aria-label="Live drone camera">
      <div className="relative grid aspect-[4/3] place-items-center overflow-hidden rounded-dialog bg-card">
        {!unavailable && src ? (
          <>
            <img
              src={src}
              alt="Live view from the RoboMaster TT"
              className={cn('size-full object-contain transition-opacity duration-200', stalled && 'opacity-50')}
            />
            {!stalled && sights?.map((sight, index) => <SightBox key={index} sight={sight} />)}
            {stalled && (
              <span className="absolute top-2 left-2 flex items-center gap-1.5 rounded-full bg-background/80 px-2 py-0.5 text-xs text-foreground backdrop-blur-sm">
                <span className="size-1.5 rounded-full bg-warn" aria-hidden />
                Signal lost
              </span>
            )}
          </>
        ) : unavailable ? (
          <Placeholder text={unavailable} />
        ) : simulator ? (
          <p role="status" className="px-4 text-center text-sm text-muted-foreground">
            The flight server is flying the simulator, so there is no drone camera.
          </p>
        ) : error ? (
          <p role="status" className="px-4 text-center text-sm text-muted-foreground">
            {error} Retrying…
          </p>
        ) : (
          // Until the first frame, the frame's own shape pulses. Like other loading marks it only
          // shows if the wait is long enough to notice.
          <div role="status" className="appear-late size-full">
            <div className="size-full bg-muted motion-safe:animate-pulse" aria-hidden />
            <span className="sr-only">Waiting for the drone camera…</span>
          </div>
        )}
      </div>
      {showCaption && (
        <p className="mt-2 text-xs text-muted-foreground">Drone camera</p>
      )}
    </section>
  )
}
