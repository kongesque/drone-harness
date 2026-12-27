import { Suspense, lazy, useCallback, useEffect, useState } from 'react'
import { ArrowLeftRight, Maximize2, Minimize2 } from 'lucide-react'
import { foundInView } from '@/events'
import { CAMERA_PATH, useCameraFeed } from '@/hooks/useCameraFeed'
import { distanceOf } from '@/lib/labels'
import { loadRoom } from '@/lib/roomFile'
import { loadTelloModel } from '@/lib/telloModel'
import { cn } from '@/lib/utils'
import { useLayoutStore } from '@/store/layout'
import { useLiveStore } from '@/store/live'
import { useMissionStore } from '@/store/mission'
import { Placeholder } from './DroneCamera'
import { SightBox } from './SightBox'

const SimulationView = lazy(() => import('./SimulationView'))
/** The simulated camera draws 15 pictures a second. */
const FRAME_INTERVAL_MS = 55

/** What the simulated drone's camera sees now, with boxes: all it knows during a search, then the thing it found. */
function RoomCamera({ big }: { big: boolean }) {
  const { src, sights, stalled, error, simulator } = useCameraFeed(CAMERA_PATH, { intervalMs: FRAME_INTERVAL_MS })
  const found = useMissionStore((state) => foundInView(state.mission))
  return (
    <div className="grid size-full place-items-center bg-muted">
      {src ? (
        // The boxes are placed on the picture, so its shape is held whatever the shape around it.
        <div className="relative aspect-[4/3] max-h-full w-full max-w-full [@container_(min-aspect-ratio:4/3)]:h-full [@container_(min-aspect-ratio:4/3)]:w-auto">
          <img src={src} alt="What the simulated drone's camera sees" className={cn('size-full object-contain', stalled && 'opacity-50')} />
          {!stalled && sights?.map((sight, index) => <SightBox key={index} sight={sight} named={big} />)}
          {!stalled && !sights && found?.box && (
            <SightBox sight={{ name: found.seen ?? '', confidence: found.confidence ?? 0, box: found.box }} wanted named={big} distance={distanceOf(found)} />
          )}
        </div>
      ) : (
        <p role="status" className={cn('px-3 text-center text-muted-foreground', big ? 'text-sm' : 'text-xs', !error && !simulator && 'sr-only')}>
          {error || simulator ? 'No camera picture' : 'Waiting for the drone camera…'}
        </p>
      )}
    </div>
  )
}

/**
 * The simulator's room: the drone in it in 3D, and in a corner what its camera sees. Both are drawn from the same room
 * and the drone's true place. A click on the small one swaps the two. A saved mission has no camera, so only the 3D view.
 */
export function RoomView({ room }: { room: string }) {
  const live = useLiveStore((state) => state.active)
  const hasCamera = useMissionStore((state) => live && state.mission.session?.room === room)
  const wide = useLayoutStore((state) => state.roomWide)
  const setWide = useLayoutStore((state) => state.setRoomWide)
  const [swapped, setSwapped] = useState(false)
  const [webglFailed, setWebglFailed] = useState(false)
  const onUnavailable = useCallback(() => setWebglFailed(true), [])
  const cameraBig = hasCamera && swapped
  // Both large files start now, alongside the 3D view's code. Errors are handled where they are used.
  useEffect(() => {
    loadTelloModel().catch(() => {})
    loadRoom(room).catch(() => {})
  }, [room])
  // Without this view nothing needs the wide panel.
  useEffect(() => () => setWide(false), [setWide])

  const large = 'absolute inset-0'
  const small =
    'absolute right-2.5 bottom-2.5 z-10 aspect-[4/3] w-[36%] max-w-72 overflow-hidden rounded-row shadow-lg'
  return (
    <section aria-label="Drone in 3D">
      <div className={cn('group relative overflow-hidden rounded-dialog bg-card', wide ? 'aspect-[16/10] max-h-[calc(100dvh-9rem)] w-full' : 'aspect-[4/3]')}>
        <div className={cn('[container-type:size]', cameraBig ? small : large)}>
          {webglFailed ? (
            <div className="size-full" onDoubleClick={() => setWebglFailed(false)}>
              <Placeholder text="3D view unavailable in this browser. Double-click to retry." quiet />
            </div>
          ) : (
            <Suspense fallback={<p role="status" className="sr-only">Loading the 3D view…</p>}>
              <SimulationView onUnavailable={onUnavailable} room={room} />
            </Suspense>
          )}
        </div>
        {hasCamera && (
          <div className={cn('[container-type:size]', cameraBig ? large : small)}>
            <RoomCamera big={cameraBig} />
          </div>
        )}
        {hasCamera && (
          <button
            type="button"
            aria-label={cameraBig ? 'Show the room large' : "Show the drone's camera large"}
            onClick={() => setSwapped(!swapped)}
            className="group/swap absolute right-2.5 bottom-2.5 z-20 grid aspect-[4/3] w-[36%] max-w-72 cursor-pointer place-items-center rounded-row focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-white"
          >
            <span className="grid size-8 place-items-center rounded-full bg-black/60 text-white opacity-0 transition-opacity duration-150 group-hover/swap:opacity-100 group-focus-visible/swap:opacity-100">
              <ArrowLeftRight className="size-4" aria-hidden />
            </span>
          </button>
        )}
        <button
          type="button"
          aria-label={wide ? 'Make the view smaller' : 'Make the view larger'}
          title={wide ? 'Smaller' : 'Larger'}
          onClick={() => setWide(!wide)}
          className="absolute top-2 right-2 z-20 grid size-8 cursor-pointer place-items-center rounded-row bg-black/45 text-white opacity-70 transition-opacity duration-150 hover:opacity-100 focus-visible:opacity-100 focus-visible:outline-2 focus-visible:outline-white"
        >
          {wide ? <Minimize2 className="size-4" aria-hidden /> : <Maximize2 className="size-4" aria-hidden />}
        </button>
      </div>
      <p className="mt-2 text-xs text-muted-foreground">
        {cameraBig ? 'What the simulated TT sees' : 'Simulated TT'}
      </p>
    </section>
  )
}
