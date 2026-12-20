import { create } from 'zustand'
import { parseRoute } from '@/lib/routes'

/**
 * Which page the main column shows: the missions (New mission, or the open mission) or the
 * Benchmark page, with one run open or the list. The address bar follows it (store/navigation.ts).
 */
export type Page = { kind: 'missions' } | { kind: 'benchmark'; id: string | null }

/**
 * Loading `/benchmark` starts on the Benchmark page, so a reload does not flash New mission while
 * the app checks the server. If the server turns out not to offer it, the app goes home.
 */
function initialPage(): Page {
  try {
    const route = parseRoute(window.location.pathname)
    return route.kind === 'benchmark' ? route : { kind: 'missions' }
  } catch {
    return { kind: 'missions' }
  }
}

export const usePageStore = create<{ page: Page }>()(() => ({ page: initialPage() }))

export function showPage(page: Page): void {
  usePageStore.setState({ page })
}

/** The Benchmark page is open: no top bar and no live panel, as on New mission. */
export function useBenchmarkPage(): boolean {
  return usePageStore((state) => state.page.kind === 'benchmark')
}
