import { useId, useRef, useState } from 'react'
import { CircleCheck, LoaderCircle, TriangleAlert, Video, Wifi } from 'lucide-react'
import { LiveDroneCamera } from '@/components/state/LiveDroneCamera'
import { Button } from '@/components/ui/button'
import { Popover, PopoverContent, PopoverTitle, PopoverTrigger } from '@/components/ui/popover'
import { testDroneConnection, type ConnectionTestResult } from '@/sources/live'

const PREVIEW_PATH = '/api/ui/connection/camera'

export function TestDroneConnection() {
  const titleId = useId()
  const testVersion = useRef(0)
  const latestTest = useRef(Promise.resolve())
  const activePreview = useRef<string | null>(null)
  const pendingStop = useRef(Promise.resolve())
  const [result, setResult] = useState<ConnectionTestResult | null>(null)
  const [preview, setPreview] = useState<string | null>(null)
  const [stopping, setStopping] = useState(false)
  const [stopError, setStopError] = useState<string>()

  const stopPreview = () => {
    const viewer = activePreview.current
    if (!viewer) return pendingStop.current
    activePreview.current = null
    setPreview(null)
    setStopping(true)
    pendingStop.current = fetch(`${PREVIEW_PATH}/stop?viewer=${viewer}`, {
      method: 'POST', keepalive: true, signal: AbortSignal.timeout(15_000),
    })
      .then((response) => {
        if (!response.ok) setStopError('The camera is still stopping. Give it a moment before previewing again.')
      })
      .catch(() => setStopError('Could not confirm the camera stopped.'))
      .finally(() => setStopping(false))
    return pendingStop.current
  }

  const test = () => {
    const version = ++testVersion.current
    const previous = latestTest.current
    const stopped = stopPreview()
    setResult(null)
    setStopError(undefined)
    latestTest.current = (async () => {
      await Promise.all([previous, stopped])
      if (version !== testVersion.current) return
      const result = await testDroneConnection()
      if (version === testVersion.current) setResult(result)
    })()
  }

  const togglePreview = () => {
    if (preview) {
      void stopPreview()
      return
    }
    const viewer = crypto.randomUUID()
    activePreview.current = viewer
    setStopError(undefined)
    setPreview(viewer)
  }

  return (
    <Popover onOpenChange={(open) => {
      if (open) test()
      else {
        testVersion.current++
        void stopPreview()
      }
    }}>
      <PopoverTrigger asChild>
        <Button variant="ghost" className="h-7 px-2 text-xs">
          <Wifi className="size-3.5" aria-hidden />
          Test connection
        </Button>
      </PopoverTrigger>
      <PopoverContent
        aria-labelledby={titleId}
        className="max-h-[var(--radix-popover-content-available-height)] w-80 max-w-[calc(100vw-2rem)] gap-3 overflow-y-auto"
      >
        <PopoverTitle id={titleId}>Drone connection</PopoverTitle>
        <p role="status" className="flex items-start gap-2 text-sm leading-5 text-text-secondary">
          {result === null ? (
            <LoaderCircle className="mt-0.5 size-4 shrink-0 motion-safe:animate-spin" aria-hidden />
          ) : result.ok ? (
            <CircleCheck className="mt-0.5 size-4 shrink-0 text-ok" aria-hidden />
          ) : (
            <TriangleAlert className="mt-0.5 size-4 shrink-0 text-warn" aria-hidden />
          )}
          <span>{result?.message ?? 'Checking the aircraft link…'}</span>
        </p>
        {preview && <LiveDroneCamera endpoint={`${PREVIEW_PATH}/frame?viewer=${preview}`} showCaption={false} />}
        {stopError && <p role="status" className="text-xs text-warn">{stopError}</p>}
        <div className="flex flex-wrap gap-1">
          <Button variant="ghost" className="text-xs disabled:opacity-50" disabled={result === null} onClick={test}>
            Test again
          </Button>
          <Button
            variant="secondary"
            className="text-xs disabled:opacity-50"
            disabled={!result?.ok || stopping}
            onClick={togglePreview}
          >
            <Video className="size-3.5" aria-hidden />
            {stopping ? 'Stopping…' : preview ? 'Stop preview' : 'Preview camera'}
          </Button>
        </div>
      </PopoverContent>
    </Popover>
  )
}
