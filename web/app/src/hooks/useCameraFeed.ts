import { useEffect, useState } from 'react'
import type { Sight } from '@/components/state/SightBox'

export const CAMERA_PATH = '/api/ui/camera/frame'
/** The real drone's video is decoded this often. */
const FRAME_INTERVAL_MS = 125
const RETRY_MS = 1000
/** The server has no drone camera because it flies the simulator: look again now and then, not every second. */
const NO_DRONE_RETRY_MS = 5000
const REQUEST_TIMEOUT_MS = 3000
/** The last frame stays on screen, marked as lost, this long after the frames stop. Then it goes. */
const STALE_MS = 2500

interface Feed {
  endpoint: string
  src?: string
  /** What the vision model sees in this frame, while the drone looks for something. */
  sights?: Sight[]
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

/** The boxes that came with a frame. Without a search the server sends none. */
function sightsOf(response: Response): Sight[] | undefined {
  const header = response.headers.get('X-Sights')
  if (!header) return undefined
  try {
    return JSON.parse(header) as Sight[]
  } catch {
    return undefined
  }
}

/**
 * The newest picture from a camera of the flight server, asked for again and again while the page shows it. Give
 * `unavailable` a reason (for example the drone is not connected) to stop asking.
 */
export function useCameraFeed(endpoint: string, { unavailable, intervalMs = FRAME_INTERVAL_MS }: { unavailable?: string; intervalMs?: number } = {}): Omit<Feed, 'endpoint'> {
  const [feed, setFeed] = useState<Feed>()

  useEffect(() => {
    if (unavailable) return
    let disposed = false
    let nextRequest: ReturnType<typeof setTimeout> | undefined
    let request: AbortController | undefined
    let currentUrl: string | undefined
    let lastFrameAt = 0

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
            show({ src: url, sights: sightsOf(response) })
            delay = intervalMs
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
  }, [endpoint, unavailable, intervalMs])

  return feed?.endpoint === endpoint ? feed : {}
}
