import { useSyncExternalStore } from 'react'

/**
 * Two breakpoints decide how the panels sit. Below 1200 px the live panel floats over the
 * conversation instead of taking space from it. Below 900 px the sidebar floats too, and starts
 * closed. Above that, both sit beside the conversation, as on a laptop screen.
 *
 * Below 640 px there is no room beside a menu for a side menu.
 */
const COMPACT = '(max-width: 1199px)'
const NARROW = '(max-width: 899px)'
const PHONE = '(max-width: 639px)'

function watch(query: string) {
  const subscribe = (notify: () => void) => {
    const media = window.matchMedia(query)
    media.addEventListener('change', notify)
    return () => media.removeEventListener('change', notify)
  }
  return () => useSyncExternalStore(subscribe, () => window.matchMedia(query).matches, () => false)
}

/** The same question outside a component. False where there is no browser to ask. */
export function isCompact(): boolean {
  return typeof window !== 'undefined' && typeof window.matchMedia === 'function' && window.matchMedia(COMPACT).matches
}

export const useCompact = watch(COMPACT)
export const useNarrow = watch(NARROW)
export const usePhone = watch(PHONE)
/** A finger rather than a mouse: there is likely no Esc key to press. */
export const useTouch = watch('(pointer: coarse)')
