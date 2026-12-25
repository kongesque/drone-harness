import { Drone, Monitor } from 'lucide-react'
import { Segmented } from '@/components/ui/segmented'
import { useDroneSwitchStore } from '@/store/droneSwitch'
import { useLayoutStore } from '@/store/layout'

const OPTIONS = [
  { value: 'real', label: 'Drone', Icon: Drone },
  { value: 'sim', label: 'Simulator', Icon: Monitor },
] as const

/**
 * "Drone | Simulator": where the next run flies. It lives in the start box, next to the plus
 * button, shows what the flight server is flying, and switches it. Both sides look the same when
 * chosen: during a run, the word beside the drone icon in the top bar says which one flies.
 */
export function FlightModeSwitch({ className }: { className?: string }) {
  const flightMode = useLayoutStore((state) => state.flightMode)
  const choose = useDroneSwitchStore((state) => state.choose)

  return (
    <Segmented
      label="Where the drone flies"
      options={OPTIONS}
      value={flightMode}
      onChange={(value) => void choose(value)}
      className={className}
    />
  )
}
