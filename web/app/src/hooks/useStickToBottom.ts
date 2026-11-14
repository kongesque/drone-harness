import { useCallback, useEffect, useRef, useState } from 'react'

const NEAR_BOTTOM_PX = 80

/**
 * Keeps a scroll container pinned to the bottom while content grows (like a chat), unless the
 * user scrolls up. Exposes `atBottom` so the UI can offer a "jump to latest" control.
 */
export function useStickToBottom() {
  const scrollRef = useRef<HTMLDivElement>(null)
  const contentRef = useRef<HTMLDivElement>(null)
  const stuck = useRef(true)
  const [atBottom, setAtBottom] = useState(true)

  const behavior = (): ScrollBehavior =>
    window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth'

  useEffect(() => {
    const scroller = scrollRef.current
    const content = contentRef.current
    if (!scroller || !content) return

    const onScroll = () => {
      const near = scroller.scrollHeight - scroller.scrollTop - scroller.clientHeight < NEAR_BOTTOM_PX
      stuck.current = near
      setAtBottom(near)
    }
    const observer = new ResizeObserver(() => {
      if (stuck.current) scroller.scrollTo({ top: scroller.scrollHeight, behavior: behavior() })
    })

    scroller.addEventListener('scroll', onScroll, { passive: true })
    observer.observe(content)
    return () => {
      scroller.removeEventListener('scroll', onScroll)
      observer.disconnect()
    }
  }, [])

  const scrollToBottom = useCallback(() => {
    const scroller = scrollRef.current
    if (!scroller) return
    stuck.current = true
    scroller.scrollTo({ top: scroller.scrollHeight, behavior: behavior() })
  }, [])

  return { scrollRef, contentRef, atBottom, scrollToBottom }
}
