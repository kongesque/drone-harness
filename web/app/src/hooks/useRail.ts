import { useNarrow } from '@/lib/viewport'
import { useLayoutStore } from '@/store/layout'

/**
 * The sidebar, as one thing to read and toggle. On a wide screen it is the remembered setting and
 * sits beside the conversation. On a narrow one it is a drawer over the conversation that starts
 * closed, is not remembered, and closes itself when you pick something.
 */
export function useRail() {
  const narrow = useNarrow()
  const leftOpen = useLayoutStore((state) => state.leftOpen)
  const drawerOpen = useLayoutStore((state) => state.railDrawerOpen)
  const toggleLeft = useLayoutStore((state) => state.toggleLeft)
  const setDrawer = useLayoutStore((state) => state.setRailDrawerOpen)

  return {
    /** The sidebar floats over the page. */
    overlay: narrow,
    open: narrow ? drawerOpen : leftOpen,
    toggle: () => (narrow ? setDrawer(!drawerOpen) : toggleLeft()),
    /** After choosing something in the drawer. A no-op beside the conversation. */
    dismiss: () => {
      if (narrow) setDrawer(false)
    },
  }
}
