import { create } from 'zustand'

/**
 * Which page the main column shows: the missions (New mission, or the open mission) or the
 * Benchmark page, with one run open or the list. The address bar follows it (store/navigation.ts).
 */
export type Page = { kind: 'missions' } | { kind: 'benchmark'; id: string | null }

export const usePageStore = create<{ page: Page }>()(() => ({ page: { kind: 'missions' } }))

export function showPage(page: Page): void {
  usePageStore.setState({ page })
}

/** The Benchmark page is open: no top bar and no live panel, as on New mission. */
export function useBenchmarkPage(): boolean {
  return usePageStore((state) => state.page.kind === 'benchmark')
}
