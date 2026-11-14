import { SCHEMA_VERSION, type PreflightCheckId, type UiEvent } from '@/events'
import { useMissionStore } from '@/store/mission'

/** Time between one automatic check passing and the next. */
export const PREFLIGHT_STEP_MS = 300

/** The checks the backend would run by itself, and what it would say about each in simulation. */
const AUTOMATIC_CHECKS: [PreflightCheckId, string][] = [
  ['ui_pi_link', 'Mac to Pi, 3 ms'],
  ['pi_drone_link', 'Simulated drone'],
  ['llm_reachable', 'Reply in 140 ms'],
  ['telemetry_fresh', 'Last sample 0.1 s ago'],
  ['battery', '94%'],
  ['geofence', 'Max altitude 150 cm'],
  ['stop_button', 'Simulated in SIM mode'],
]

type NewEvent = UiEvent extends infer E ? (E extends UiEvent ? Omit<E, 'seq' | 't'> : never) : never

/**
 * Stand-in for the backend's pre-flight while the UI has no live connection. It opens a
 * simulated session, reports every check as pending, then passes the automatic ones one by one.
 * "Area clear" stays pending until a person confirms it (see replayEcho). Returns a function
 * that cancels whatever has not happened yet.
 */
export function startReplayPreflight(): () => void {
  const startedAt = performance.now()
  let seq = 0
  const emit = (event: NewEvent) => {
    useMissionStore
      .getState()
      .push([{ ...event, seq: ++seq, t: Math.round(performance.now() - startedAt) } as UiEvent])
  }

  emit({
    type: 'session.started',
    schemaVersion: SCHEMA_VERSION,
    mode: 'sim',
    limits: { maxAltitudeCm: 150, minBatteryPct: 20 },
  })
  emit({ type: 'link.status', link: 'ui_pi', state: 'ok', latencyMs: 3 })
  emit({ type: 'link.status', link: 'pi_drone', state: 'ok', latencyMs: 28 })
  emit({ type: 'link.status', link: 'pi_llm', state: 'ok', latencyMs: 140 })
  for (const [check] of AUTOMATIC_CHECKS) emit({ type: 'preflight.check', check, state: 'pending' })
  emit({ type: 'preflight.check', check: 'area_clear', state: 'pending', detail: 'Waiting for you' })

  const timers = AUTOMATIC_CHECKS.map(([check, detail], index) =>
    setTimeout(() => emit({ type: 'preflight.check', check, state: 'pass', detail }), PREFLIGHT_STEP_MS * (index + 1)),
  )
  return () => timers.forEach(clearTimeout)
}
