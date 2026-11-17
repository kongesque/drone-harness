import { parseEventLog } from '../events/parse.ts'
import type { UiEvent } from '../events/types.ts'

/**
 * Recorded event logs from ../fixtures (JSONL, one event per line), as raw text. Test data only:
 * the app does not import this, so the recordings are not part of the build.
 */
const rawLogs = import.meta.glob<string>('@fixtures/*.jsonl', {
  query: '?raw',
  import: 'default',
  eager: true,
})

function nameOf(path: string): string {
  return (path.split('/').pop() ?? path).replace(/\.jsonl$/, '')
}

/** Fixture names without directory or extension, for example "partial-rotation.llm-replan". */
export const FIXTURE_NAMES: string[] = Object.keys(rawLogs).map(nameOf).sort()

export function loadFixture(name: string): UiEvent[] {
  const entry = Object.entries(rawLogs).find(([path]) => nameOf(path) === name)
  if (!entry) throw new Error(`Unknown fixture "${name}". Known: ${FIXTURE_NAMES.join(', ')}`)
  return parseEventLog(entry[1])
}
