import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import type { KeyboardEvent, PointerEvent } from 'react'
import { createHoldTracker } from '@/lib/safety'

const isActivationKey = (key: string) => key === ' ' || key === 'Enter'

/**
 * Press-and-hold confirmation for a dangerous action. The action runs only if the pointer or key
 * stays down for `durationMs`. Letting go, leaving the button, or losing focus cancels it.
 *
 * Completion is driven by a timer, not by animation frames, so it fires on time even if the
 * browser throttles frames. `progress` (0 to 1) only drives the fill on the button, and is
 * updated from animation frames. Works with a mouse, touch, and the keyboard.
 */
export function useHoldToConfirm(durationMs: number, onConfirm: () => void) {
  const [progress, setProgress] = useState(0)
  const tracker = useMemo(() => createHoldTracker(durationMs), [durationMs])
  const frame = useRef(0)
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined)
  const onConfirmRef = useRef(onConfirm)

  useEffect(() => {
    onConfirmRef.current = onConfirm
  }, [onConfirm])

  const cancel = useCallback(() => {
    cancelAnimationFrame(frame.current)
    clearTimeout(timer.current)
    tracker.cancel()
    setProgress(0)
  }, [tracker])

  const complete = useCallback(() => {
    cancel()
    onConfirmRef.current()
  }, [cancel])

  const start = useCallback(() => {
    if (tracker.active) return
    tracker.start(performance.now())
    timer.current = setTimeout(() => {
      if (tracker.active) complete()
    }, durationMs)
    const loop = (now: number) => {
      const result = tracker.update(now)
      if (result.done) {
        complete()
        return
      }
      setProgress(result.progress)
      frame.current = requestAnimationFrame(loop)
    }
    frame.current = requestAnimationFrame(loop)
  }, [tracker, durationMs, complete])

  // Never leave a timer or frame callback running after the button is gone.
  useEffect(() => cancel, [cancel])

  const bind = {
    onPointerDown: (event: PointerEvent<HTMLElement>) => {
      if (event.button === 0) start()
    },
    onPointerUp: cancel,
    onPointerLeave: cancel,
    onPointerCancel: cancel,
    onBlur: cancel,
    onKeyDown: (event: KeyboardEvent<HTMLElement>) => {
      if (isActivationKey(event.key) && !event.repeat) {
        event.preventDefault()
        start()
      }
    },
    onKeyUp: (event: KeyboardEvent<HTMLElement>) => {
      if (isActivationKey(event.key)) cancel()
    },
  }

  return { progress, bind, cancel }
}
