import type { UiEvent } from '@/events'
import type { EventSink } from './types.ts'

/**
 * Replays a recorded event log through an EventSink, with play, pause, speed, and seek.
 *
 * It has no timers of its own. Time only moves when `tick(dtMs)` is called, so tests are
 * deterministic and the driver (requestAnimationFrame in the app) lives elsewhere.
 * Position is log time in milliseconds: the same clock as each event's `t`.
 */

export type PlayerStatus = 'idle' | 'paused' | 'playing' | 'ended'

export interface PlayerSnapshot {
  status: PlayerStatus
  speed: number
  /** Log time in ms. */
  position: number
  /** `t` of the last event. */
  duration: number
  /** Number of events delivered so far. */
  index: number
  total: number
}

/** `tick` is the high-frequency path, so listeners may throttle it. Everything else is a user action. */
export type ChangeReason = 'tick' | 'control'

export const MIN_SPEED = 0.25
export const MAX_SPEED = 32

/** How many events have `t <= time`. Events are sorted by `t`. */
function countUpTo(events: readonly UiEvent[], time: number): number {
  let low = 0
  let high = events.length
  while (low < high) {
    const mid = (low + high) >> 1
    if (events[mid].t <= time) low = mid + 1
    else high = mid
  }
  return low
}

export class FixturePlayer {
  private events: readonly UiEvent[] = []
  private status: PlayerStatus = 'idle'
  private speed = 1
  private position = 0
  /** Where a replay begins: the moment the run starts, so the instruction is on screen at once. */
  private startAt = 0
  private index = 0
  private readonly sink: EventSink
  private readonly onChange: (snapshot: PlayerSnapshot, reason: ChangeReason) => void

  constructor(
    sink: EventSink,
    onChange: (snapshot: PlayerSnapshot, reason: ChangeReason) => void = () => {},
  ) {
    this.sink = sink
    this.onChange = onChange
  }

  get duration(): number {
    return this.events.at(-1)?.t ?? 0
  }

  get snapshot(): PlayerSnapshot {
    return {
      status: this.status,
      speed: this.speed,
      position: this.position,
      duration: this.duration,
      index: this.index,
      total: this.events.length,
    }
  }

  /**
   * Loads a log and shows its state at the moment the run starts (time zero when it has none),
   * which includes the instruction. The setup before that is not worth watching. It starts paused.
   */
  load(events: readonly UiEvent[]): void {
    this.events = events
    this.startAt = events.find((event) => event.type === 'run.started')?.t ?? 0
    this.position = this.startAt
    this.index = countUpTo(events, this.startAt)
    this.status = events.length === 0 ? 'idle' : 'paused'
    this.sink.replace(events.slice(0, this.index))
    this.emit('control')
  }

  play(): void {
    if (this.status === 'idle' || this.status === 'playing') return
    if (this.status === 'ended') this.moveTo(this.startAt)
    this.status = 'playing'
    this.emit('control')
  }

  pause(): void {
    if (this.status !== 'playing') return
    this.status = 'paused'
    this.emit('control')
  }

  toggle(): void {
    if (this.status === 'playing') this.pause()
    else this.play()
  }

  setSpeed(speed: number): void {
    this.speed = Math.min(MAX_SPEED, Math.max(MIN_SPEED, speed))
    this.emit('control')
  }

  /** Jumps to a log time. Forward seeks deliver the skipped events; backward seeks rebuild state. */
  seek(ms: number): void {
    if (this.status === 'idle') return
    this.moveTo(ms)
    this.emit('control')
  }

  restart(): void {
    if (this.status === 'idle') return
    this.moveTo(this.startAt)
    this.status = 'playing'
    this.emit('control')
  }

  /** Advances log time by `dtMs` of wall-clock time (scaled by speed) while playing. */
  tick(dtMs: number): void {
    if (this.status !== 'playing' || dtMs <= 0) return
    const target = Math.min(this.duration, this.position + dtMs * this.speed)
    const next = countUpTo(this.events, target)
    if (next > this.index) this.sink.push(this.events.slice(this.index, next))
    this.index = next
    this.position = target
    if (this.index === this.events.length && this.position >= this.duration) this.status = 'ended'
    this.emit('tick')
  }

  private moveTo(ms: number): void {
    const target = Math.min(this.duration, Math.max(0, ms))
    const next = countUpTo(this.events, target)
    if (next > this.index) this.sink.push(this.events.slice(this.index, next))
    else if (next < this.index) this.sink.replace(this.events.slice(0, next))
    this.index = next
    this.position = target
    const atEnd = next === this.events.length && target >= this.duration
    if (atEnd) this.status = 'ended'
    else if (this.status === 'ended') this.status = 'paused'
  }

  private emit(reason: ChangeReason): void {
    this.onChange(this.snapshot, reason)
  }
}
