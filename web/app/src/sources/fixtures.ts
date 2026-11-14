import { fixtureTitle } from '../lib/labels.ts'
import { parseEventLog } from '../events/parse.ts'
import type { RunStartedEvent, Strategy, UiEvent } from '../events/types.ts'

/**
 * Recorded event logs from ../fixtures (JSONL, one event per line), bundled as raw text.
 * Used by tests now and by the FixturePlayer later.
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

export interface FixtureSummary {
  name: string
  title: string
  /** What the user asked, taken from the recording's first run. */
  instruction: string
  strategy: Strategy
}

/** The demo order: the hero scenario first, then its silent-failure contrast, then the rest. */
const PREFERRED_ORDER = ['partial-rotation.llm-replan', 'partial-rotation.open-loop', 'limit-conflict.rule-based']

let summaries: FixtureSummary[] | undefined

/** One summary per recording, read from its events, so the UI never hard-codes scenario text. */
export function describeFixtures(): FixtureSummary[] {
  summaries ??= FIXTURE_NAMES.map((name) => {
    const started = loadFixture(name).find((event): event is RunStartedEvent => event.type === 'run.started')
    return {
      name,
      title: fixtureTitle(name),
      instruction: started?.instruction ?? '',
      strategy: started?.strategy ?? 'llm_replan',
    }
  }).sort((a, b) => rank(a.name) - rank(b.name))
  return summaries
}

function rank(name: string): number {
  const index = PREFERRED_ORDER.indexOf(name)
  return index === -1 ? PREFERRED_ORDER.length : index
}

/** Lowercase words only, with the degree sign read as "degrees", so "90°" and "90 degrees" match. */
function normalize(text: string): string {
  return text
    .toLowerCase()
    .replaceAll('°', ' degrees ')
    .replace(/[^\p{L}\p{N}]+/gu, ' ')
    .trim()
}

/**
 * The recording whose instruction matches what was typed, if any. Several recordings can share an
 * instruction (the same mission under different strategies); the LLM-replan one wins.
 */
export function findFixtureByInstruction(text: string): string | undefined {
  const wanted = normalize(text)
  if (!wanted) return undefined
  const matches = describeFixtures().filter((fixture) => normalize(fixture.instruction) === wanted)
  return (matches.find((fixture) => fixture.strategy === 'llm_replan') ?? matches[0])?.name
}
