import type { Mode } from '@/events'

/** One line under the box, saying what the chosen side means. */
export const FLIGHT_MODE_HINT: Record<Mode, string> = {
  sim: 'Practice on screen. Nothing flies.',
  real: 'Flies the real drone. Clear the area first.',
}
