import { useSyncExternalStore } from 'react'

/**
 * Two breakpoints decide how the panels sit. Below 1200 px the live panel floats over the
 * conversation instead of taking space from it. Below 900 px the sidebar floats too, and starts
 * closed. Both panels dock beside the conversation at 1200 px and wider.
 */
const COMPACT = '(max-width: 1199px)'
const NARROW = '(max-width: 899px)'

export function isCompactViewport(): boolean {
  return typeof window !== 'undefined' && (window.matchMedia?.(COMPACT).matches ?? false)
}

function watch(query: string) {
  const subscribe = (notify: () => void) => {
    const media = window.matchMedia(query)
    media.addEventListener('change', notify)
    return () => media.removeEventListener('change', notify)
  }
  return () => useSyncExternalStore(subscribe, () => window.matchMedia(query).matches, () => false)
}

export const useCompact = watch(COMPACT)
export const useNarrow = watch(NARROW)
