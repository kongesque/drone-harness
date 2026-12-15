import { StatePanel } from '@/components/state/StatePanel'
import { useCompact } from '@/lib/viewport'
import { cn } from '@/lib/utils'
import { useLayoutStore } from '@/store/layout'
import { useChatsStore } from '@/store/chats'
import { useHasMission, useLiveDrone } from '@/store/live'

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
  const opening = useChatsStore((state) => state.opening !== null)
  const open = wanted && (hasMission || liveDrone) && !opening
  // Keep the chat column steady while loading, with the previous mission's panel hidden.
  const reserveSpace = wanted && opening && !compact
  return (
    <>
      {compact && open && <div className="absolute inset-0 z-10 bg-overlay" onClick={() => setOpen(false)} aria-hidden />}
      <aside
        aria-label="Live session"
        inert={!open}
        className={cn(
          'shrink-0 overflow-hidden bg-background',
          compact && 'absolute inset-y-0 right-0 z-20',
          open || reserveSpace ? 'w-[22rem] max-w-[calc(100vw-3rem)] border-l-[0.5px] border-border' : 'w-0',
          reserveSpace && 'invisible',
          compact && open && 'shadow-2xl',
        )}
      >
        <div className={cn('h-full w-full', reserveSpace && 'hidden')}>
          {(!liveDrone || open) && <StatePanel liveCamera={liveDrone} />}
        </div>
      </aside>
    </>
  )
}
