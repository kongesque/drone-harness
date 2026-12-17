import { useEffect, useState } from 'react'
import type { DroneReading } from '@/events/types'
import { fetchDroneReading } from '@/sources/drone'

const POLL_MS = 500

/** Asks for the drone's reading twice a second while mounted. Undefined until the first answer. */
export function useDroneReading(): DroneReading | null | undefined {
  const [reading, setReading] = useState<DroneReading | null>()
  useEffect(() => {
    let disposed = false
    let next: ReturnType<typeof setTimeout> | undefined
    async function poll() {
      const value = await fetchDroneReading()
      if (disposed) return
      setReading(value)
      next = setTimeout(poll, POLL_MS)
    }
    void poll()
    return () => {
      disposed = true
      clearTimeout(next)
    }
  }, [])
  return reading
}
