import { REQUIRED_PREFLIGHT_CHECKS, type CheckState, type MissionState, type PreflightCheckId } from '@/events'

/**
 * The pre-flight checklist as the UI shows it. The backend reports each check as a
 * `preflight.check` event. The UI never decides that something passed.
 */

/**
 * Whether a run needs the pre-flight checks to pass first. Off for now, while the rest of the UI
 * is being built: the New mission page goes straight to the instruction box and starting a run is
 * not gated. Turn it back on before any real flight: the checklist, its gate in the request path,
 * and the simulated checks are all still in place and only wait on this switch.
 */
export const PREFLIGHT_REQUIRED = false

export const PREFLIGHT_LABEL: Record<PreflightCheckId, string> = {
  ui_pi_link: 'Mac to Pi link',
  pi_drone_link: 'Pi to drone link',
  llm_reachable: 'LLM reachable',
  telemetry_fresh: 'Telemetry fresh',
  battery: 'Battery',
  geofence: 'Safety limits set',
  stop_button: 'Hardware stop button',
  area_clear: 'Flight area clear',
}

/** "waiting" means the backend has not reported on this check yet. */
export type RowState = CheckState | 'waiting'

export interface PreflightRow {
  id: PreflightCheckId
  label: string
  state: RowState
  detail?: string
  /** A person has to confirm this one in the UI. */
  human: boolean
}

export function preflightRows(preflight: MissionState['preflight']): PreflightRow[] {
  return REQUIRED_PREFLIGHT_CHECKS.map((id) => ({
    id,
    label: PREFLIGHT_LABEL[id],
    state: preflight[id]?.state ?? 'waiting',
    detail: preflight[id]?.detail,
    human: id === 'area_clear',
  }))
}

export interface PreflightSummary {
  passed: number
  total: number
  failed: number
  /** Every check has passed. */
  ready: boolean
  /** The person can confirm the area now: every automatic check has passed, and they have not yet. */
  canConfirm: boolean
}

export function summarizePreflight(rows: readonly PreflightRow[]): PreflightSummary {
  const passed = rows.filter((row) => row.state === 'pass').length
  const failed = rows.filter((row) => row.state === 'fail').length
  const automaticPassed = rows.filter((row) => !row.human).every((row) => row.state === 'pass')
  const humanDone = rows.filter((row) => row.human).every((row) => row.state === 'pass')
  return {
    passed,
    total: rows.length,
    failed,
    ready: passed === rows.length,
    canConfirm: automaticPassed && !humanDone,
  }
}
