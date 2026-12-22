import { useEffect, useRef, useState } from 'react'
import { Drone } from 'lucide-react'
import { sendCommand, type SendResult } from '@/commands/channel'
import { Segmented } from '@/components/ui/segmented'
import type { DroneCameraName } from '@/events/types'
import { cn } from '@/lib/utils'

const CAMERA_PATH = '/api/ui/camera/frame'
const FRAME_INTERVAL_MS = 125
const RETRY_MS = 1000
/** The server has no drone camera because it flies the simulator: look again now and then, not every second. */
const NO_DRONE_RETRY_MS = 5000
const REQUEST_TIMEOUT_MS = 3000
/** The last frame stays on screen, marked as lost, this long after the frames stop. Then it goes. */
const STALE_MS = 2500

const CAMERAS = [
  { value: 'front', label: 'Front' },
  { value: 'bottom', label: 'Bottom' },
] as const

/** The camera a response is about: the server names it on each one, with or without a frame. */
function cameraOf(response: Response): DroneCameraName | undefined {
  const name = response.headers.get('X-Drone-Camera')
  return name === 'front' || name === 'bottom' ? name : undefined
}

interface Feed {
  endpoint: string
  src?: string
  /** Frames have stopped, or the last request failed, but the last frame is still shown. */
  stalled?: boolean
  error?: string
  /** The server is flying the simulator, so there is nothing to wait for. */
  simulator?: boolean
}

/** Shows a frame only once it has decoded, so a new one replaces the old without a blank flash. */
async function decoded(url: string): Promise<void> {
  const image = new Image()
  image.src = url
  try {
    await image.decode()
  } catch {
    // An undecodable frame is shown as is; the browser then drops it.
  }
}

/**
 * The live view from the real drone's camera, polled as JPEG frames. Give `unavailable` a reason
 * (for example the drone is not connected) to stop asking the server and say it instead.
 *
 * With `switchable`, a Front | Bottom switch takes the caption's place. The choice is the server's and
 * every tab's, so what is shown and said here is always the camera the server names.
 */
export function LiveDroneCamera({
  endpoint = CAMERA_PATH,
  showCaption = true,
  switchable,
  unavailable,
}: {
  endpoint?: string
  showCaption?: boolean
  switchable?: boolean
  unavailable?: string
}) {
  const [feed, setFeed] = useState<Feed>()
  const { src, stalled, error, simulator } = feed?.endpoint === endpoint ? feed : ({} as Feed)
  const [camera, setCamera] = useState<DroneCameraName>()
  /** Chosen here and not yet taken by the server: nothing is asked for or shown until it is. */
  const [choosing, setChoosing] = useState<DroneCameraName>()
  const latest = useRef<DroneCameraName>(undefined)
  const paused = Boolean(unavailable) || choosing !== undefined

  async function choose(next: DroneCameraName) {
    const sending = latest.current !== undefined
    latest.current = next
    setChoosing(next)
    setFeed(undefined)
    if (sending) return // the request on its way is followed by this one
    let sent: DroneCameraName
    let result: SendResult | void
    do {
      sent = latest.current
      result = await sendCommand({ type: 'camera.show', camera: sent })
    } while (sent !== latest.current)
    latest.current = undefined
    if (result?.accepted) setCamera(sent)
    setChoosing(undefined)
  }

  useEffect(() => {
    if (paused) return
    let disposed = false
    let nextRequest: ReturnType<typeof setTimeout> | undefined
    let request: AbortController | undefined
    let currentUrl: string | undefined
    let lastFrameAt = 0
    let from: DroneCameraName | undefined

    function show(next: Omit<Feed, 'endpoint'>) {
      if (currentUrl && currentUrl !== next.src) URL.revokeObjectURL(currentUrl)
      currentUrl = next.src
      setFeed({ endpoint, ...next })
    }

    /** No new frame: keep the last one, marked as lost, until it is too old to trust. */
    function miss(error?: string, simulator?: boolean) {
      if (currentUrl && Date.now() - lastFrameAt < STALE_MS) {
        setFeed({ endpoint, src: currentUrl, stalled: true })
      } else {
        show({ error, simulator })
      }
    }

    async function update() {
      let delay = RETRY_MS
      if (!document.hidden) {
        let failure = 'Camera unavailable.'
        let simulator = false
        request = new AbortController()
        const timeout = setTimeout(() => request?.abort(), REQUEST_TIMEOUT_MS)
        try {
          const response = await fetch(endpoint, { method: 'POST', signal: request.signal })
          if (disposed) return
          const name = cameraOf(response)
          if (name && name !== from) {
            // Another camera now, chosen here or in another tab: the old picture goes at once.
            from = name
            setCamera(name)
            show({})
          }
          let frame: Blob | undefined
          if (response.ok && response.headers.get('Content-Type') === 'image/jpeg') frame = await response.blob()
          else if (response.status !== 204) {
            if (response.headers.get('Content-Type')?.includes('application/json')) {
              const body: unknown = await response.json()
              if (typeof body === 'object' && body !== null && 'error' in body && typeof body.error === 'string') {
                failure = body.error
              }
            }
            if (response.status === 404) {
              simulator = true
              delay = NO_DRONE_RETRY_MS
            }
            throw new Error(failure)
          }
          if (disposed) return
          if (frame) {
            const url = URL.createObjectURL(frame)
            await decoded(url)
            if (disposed) {
              URL.revokeObjectURL(url)
              return
            }
            lastFrameAt = Date.now()
            show({ src: url })
            delay = FRAME_INTERVAL_MS
          } else {
            miss()
          }
        } catch {
          if (disposed) return
          miss(failure, simulator)
        } finally {
          clearTimeout(timeout)
        }
      } else if (currentUrl) {
        // A hidden tab asks for nothing, and what it held is old when it comes back.
        lastFrameAt = 0
        show({})
      }
      if (!disposed) nextRequest = setTimeout(update, delay)
    }

    void update()
    return () => {
      disposed = true
      request?.abort()
      clearTimeout(nextRequest)
      if (currentUrl) URL.revokeObjectURL(currentUrl)
    }
  }, [endpoint, paused])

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
            {stalled && (
              <span className="absolute top-2 left-2 flex items-center gap-1.5 rounded-full bg-background/80 px-2 py-0.5 text-xs text-foreground backdrop-blur-sm">
                <span className="size-1.5 rounded-full bg-warn" aria-hidden />
                Signal lost
              </span>
            )}
          </>
        ) : unavailable ? (
          <div className="flex flex-col items-center gap-3 px-4 text-center">
            <span className="grid size-12 place-items-center rounded-full bg-muted-foreground text-card" aria-hidden>
              <Drone className="size-6" />
            </span>
            <p role="status" className="text-sm text-muted-foreground">
              {unavailable}
            </p>
          </div>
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
      {switchable ? (
        <Segmented
          small
          label="Camera"
          options={CAMERAS}
          value={choosing ?? camera ?? 'bottom'}
          onChange={(next) => void choose(next)}
          disabled={Boolean(unavailable)}
          className="mx-auto mt-2"
        />
      ) : (
        showCaption && (
          <p className="mt-2 text-center text-xs text-muted-foreground">
            {camera === 'bottom' ? 'Bottom Camera' : 'Drone Camera'}
          </p>
        )
      )}
    </section>
  )
}
