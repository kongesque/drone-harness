import { StatePanel } from '@/components/state/StatePanel'
import { useCompact } from '@/lib/viewport'
import { cn } from '@/lib/utils'
import { useLayoutStore } from '@/store/layout'
import { useLoadingChat } from '@/store/chats'
import { useHasMission, useLiveDrone } from '@/store/live'

/**
 * The live session panel. It opens and closes at once. When closed it is `inert`, so it cannot
 * take focus or be read by assistive technology. On a screen under 1200 px it floats over the
 * conversation, with the page dimmed behind it, instead of squeezing it.
 */
export function RightPanel() {
  const compact = useCompact()
  const wanted = useLayoutStore((state) => state.rightOpen)
  const wide = useLayoutStore((state) => state.roomWide)
  const setOpen = useLayoutStore((state) => state.setRightOpen)
  const hasMission = useHasMission()
  const liveDrone = useLiveDrone()
  const loading = useLoadingChat() !== null
  const open = wanted && hasMission && !loading
  // Keep the chat column steady while loading, with the previous mission's panel hidden.
  const reserveSpace = wanted && loading && !compact
  return (
    <>
      {compact && open && <div className="absolute inset-0 z-10 bg-overlay" onClick={() => setOpen(false)} aria-hidden />}
      <aside
        aria-label="Live session"
        inert={!open}
        className={cn(
          'shrink-0 overflow-hidden bg-background',
          compact && 'absolute inset-y-0 right-0 z-20',
          open || reserveSpace ? 'max-w-[calc(100vw-3rem)] border-l-[0.5px] border-border' : 'w-0',
          (open || reserveSpace) && (wide ? 'w-[max(22rem,min(60vw,100vw-46rem))]' : 'w-[22rem]'),
          reserveSpace && 'invisible',
          compact && open && 'shadow-2xl',
        )}
      >
        <div className={cn('h-full w-full', reserveSpace && 'hidden')}>
          {(!liveDrone || open) && <StatePanel liveDrone={liveDrone} />}
        </div>
      </aside>
    </>
  )
}
