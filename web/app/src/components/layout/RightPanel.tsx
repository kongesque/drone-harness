import { X } from 'lucide-react'
import { StatePanel } from '@/components/state/StatePanel'
import { useCompact } from '@/lib/viewport'
import { cn } from '@/lib/utils'
import { useLayoutStore } from '@/store/layout'
import { useChatsStore } from '@/store/chats'
import { useHasMission, useLiveDrone, useLiveStore } from '@/store/live'
import { IconButton } from './IconButton'

/**
 * The live session panel. It opens and closes at once. When closed it is `inert`, so it cannot
 * take focus or be read by assistive technology. On a screen under 1200 px it floats over the
 * conversation, with the page dimmed behind it, instead of squeezing it.
 */
export function RightPanel() {
  const compact = useCompact()
  const wanted = useLayoutStore((state) => state.rightOpen)
  const setOpen = useLayoutStore((state) => state.setRightOpen)
  const hasMission = useHasMission()
  const liveDrone = useLiveDrone()
  const detected = useLiveStore((state) => state.available !== null)
  const cameraOnly = !hasMission
  const opening = useChatsStore((state) => state.opening !== null)
  const open = wanted && (hasMission || detected) && !opening
  // Keep the chat column steady while loading, with the previous mission's panel hidden.
  const reserveSpace = wanted && opening && !compact
  return (
    <>
      {compact && open && <div className="absolute inset-0 z-10 bg-overlay" onClick={() => setOpen(false)} aria-hidden />}
      <aside
        id="drone-session-panel"
        aria-label={cameraOnly ? 'Drone camera' : 'Live session'}
        inert={!open}
        className={cn(
          'shrink-0 overflow-hidden bg-background',
          compact && 'absolute inset-y-0 right-0 z-20',
          open || reserveSpace ? 'w-[22rem] max-w-[calc(100vw-3rem)] border-l-[0.5px] border-border' : 'w-0',
          reserveSpace && 'invisible',
          compact && open && 'shadow-2xl',
        )}
      >
        <div className={cn('flex h-full w-full flex-col', reserveSpace && 'hidden')}>
          {cameraOnly && open && (
            <header className="flex shrink-0 items-center justify-between gap-2 px-4 pt-2">
              <h2 className="text-sm font-medium">Camera</h2>
              <IconButton label="Close camera panel" onClick={() => setOpen(false)}>
                <X />
              </IconButton>
            </header>
          )}
          {(open || (hasMission && !liveDrone)) && (
            <div className="min-h-0 flex-1">
              <StatePanel liveCamera={liveDrone} cameraOnly={cameraOnly} />
            </div>
          )}
        </div>
      </aside>
    </>
  )
}
