import { useEffect, useState } from 'react'

const CAMERA_PATH = '/api/ui/camera/frame'
const FRAME_INTERVAL_MS = 125
const RETRY_MS = 1000
const REQUEST_TIMEOUT_MS = 3000

export function LiveDroneCamera({ endpoint = CAMERA_PATH, showCaption = true }: { endpoint?: string; showCaption?: boolean }) {
  const [frame, setFrame] = useState<{ endpoint: string; src?: string; error?: string }>()
  const { src, error } = frame?.endpoint === endpoint ? frame : {}

  useEffect(() => {
    let disposed = false
    let nextRequest: ReturnType<typeof setTimeout> | undefined
    let request: AbortController | undefined
    let currentUrl: string | undefined

    function show(url?: string, error?: string) {
      if (currentUrl) URL.revokeObjectURL(currentUrl)
      currentUrl = url
      setFrame({ endpoint, src: url, error })
    }

    async function update() {
      let delay = RETRY_MS
      if (!document.hidden) {
        let failure = 'Camera unavailable.'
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
            throw new Error(failure)
          }
          if (disposed) return
          show(frame ? URL.createObjectURL(frame) : undefined)
          if (frame) delay = FRAME_INTERVAL_MS
        } catch {
          if (disposed) return
          show(undefined, failure)
        } finally {
          clearTimeout(timeout)
        }
      } else if (currentUrl) {
        show()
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
  }, [endpoint])

  return (
    <section aria-label="Live drone camera">
      <div className="grid aspect-[4/3] place-items-center overflow-hidden rounded-dialog bg-card">
        {src ? (
          <img src={src} alt="Live view from the RoboMaster TT" className="size-full object-contain" />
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
      {showCaption && <p className="mt-2 text-center text-xs text-muted-foreground">RoboMaster TT camera</p>}
    </section>
  )
}
