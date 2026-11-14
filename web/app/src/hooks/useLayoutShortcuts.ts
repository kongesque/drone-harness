import { useEffect } from 'react'
import { useLayoutStore } from '@/store/layout'
import { useRail } from './useRail'

/**
 * ⌘B / Ctrl+B toggles the left rail; adding Alt toggles the live session panel. ⌘K / Ctrl+K opens
 * the search. It lives at the app level, not in the top bar, because the New mission page has no
 * top bar.
 */
export function useLayoutShortcuts(): void {
  const rail = useRail()
  const toggleLeft = rail.toggle
  const toggleRight = useLayoutStore((state) => state.toggleRight)

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (!(event.metaKey || event.ctrlKey)) return
      if (event.code === 'KeyK') {
        event.preventDefault()
        const { settingsOpen, searchOpen, setSearchOpen } = useLayoutStore.getState()
        if (!settingsOpen) setSearchOpen(!searchOpen)
        return
      }
      if (event.code !== 'KeyB') return
      event.preventDefault()
      if (event.altKey) toggleRight()
      else toggleLeft()
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [toggleLeft, toggleRight])
}
