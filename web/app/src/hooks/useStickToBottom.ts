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

    const nearBottom = () => scroller.scrollHeight - scroller.scrollTop - scroller.clientHeight < NEAR_BOTTOM_PX
    const onScroll = () => {
      const near = nearBottom()
      stuck.current = near
      setAtBottom(near)
    }
    // Using a control in the thread (opening a run's steps, say) means reading, not following:
    // the content that grows is the thing you opened, so it must not be scrolled away from you.
    const onClick = (event: MouseEvent) => {
      if (event.target instanceof Element && event.target.closest('button')) stuck.current = false
    }
    // The first call comes with the first layout, before anything is painted: an opened mission
    // starts at its latest message rather than visibly scrolling down to it. Growth after that
    // (a run going on) glides. When not following, growth can still move the bottom away, so the
    // jump button follows the geometry, not just scrolling.
    let first = true
    const observer = new ResizeObserver(() => {
      if (stuck.current) scroller.scrollTo({ top: scroller.scrollHeight, behavior: first ? 'instant' : behavior() })
      else setAtBottom(nearBottom())
      first = false
    })

    scroller.addEventListener('scroll', onScroll, { passive: true })
    scroller.addEventListener('click', onClick, { capture: true })
    observer.observe(content)
    return () => {
      scroller.removeEventListener('scroll', onScroll)
      scroller.removeEventListener('click', onClick, { capture: true })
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
