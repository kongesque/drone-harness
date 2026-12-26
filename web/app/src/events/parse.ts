import type { UiEvent, UiEventType } from './types.ts'

/**
 * Compile-time exhaustive: adding an event to the UiEvent union without listing it here
 * (or listing one that does not exist) is a type error. This keeps the runtime check from
 * drifting away from the types.
 */
const KNOWN_TYPES: Record<UiEventType, true> = {
  'session.started': true,
  'link.status': true,
  'drone.battery': true,
  'preflight.check': true,
  'safety.state': true,
  'system.notice': true,
  'limits.changed': true,
  'chat.titled': true,
  'chat.resumed': true,
  'run.started': true,
  'llm.call_started': true,
  'llm.call_finished': true,
  'plan.created': true,
  'plan.revised': true,
  'plan.approved': true,
  'message.user': true,
  'message.agent': true,
  'question.asked': true,
  'task.started': true,
  'safety.verdict': true,
  'command.sent': true,
  'command.result': true,
  'fault.injected': true,
  'telemetry.sample': true,
  'truth.sample': true,
  'find.look': true,
  'find.verdict': true,
  'verify.started': true,
  'verify.result': true,
  'diagnosis.created': true,
  'correction.chosen': true,
  'run.finished': true,
}

export function isUiEventType(type: string): type is UiEventType {
  return Object.hasOwn(KNOWN_TYPES, type)
}

/**
 * Parses one JSON line. This checks the envelope only (known type, numeric seq and t);
 * payload fields are trusted. Throws on anything else, so fixture drift fails loudly.
 */
export function parseEventLine(line: string): UiEvent {
  return parseEvent(JSON.parse(line))
}

/** Checks an already-decoded event, as parseEventLine does. */
export function parseEvent(value: unknown): UiEvent {
  if (typeof value !== 'object' || value === null) {
    throw new Error(`Event is not an object: ${JSON.stringify(value)?.slice(0, 80)}`)
  }
  const record = value as Record<string, unknown>
  if (typeof record.type !== 'string' || !isUiEventType(record.type)) {
    throw new Error(`Unknown event type: ${String(record.type)}`)
  }
  if (typeof record.seq !== 'number' || typeof record.t !== 'number') {
    throw new Error(`Event "${record.type}" is missing numeric seq or t`)
  }
  return value as UiEvent
}

/** Parses a JSONL event log (one event per line, blank lines ignored). */
export function parseEventLog(text: string): UiEvent[] {
  return text
    .split('\n')
    .filter((line) => line.trim() !== '')
    .map(parseEventLine)
}
