import type { UiEvent } from '@/events'

/**
 * Where events go. The mission store implements this. Every event source (the fixture
 * player now, a live socket later) talks to the same interface, so the UI cannot tell them apart.
 */
export interface EventSink {
  /** Deliver the next events in order. */
  push(events: readonly UiEvent[]): void
  /** Discard all state and rebuild it from this prefix of the log (seek backwards, resync). */
  replace(events: readonly UiEvent[]): void
}
