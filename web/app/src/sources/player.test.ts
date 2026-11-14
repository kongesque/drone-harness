import { describe, expect, it } from 'vitest'
import { createInitialState, reduceAll, type MissionState, type UiEvent } from '@/events'
import { loadFixture } from './fixtures.ts'
import { FixturePlayer, MAX_SPEED, type PlayerSnapshot } from './player.ts'
import type { EventSink } from './types.ts'

const FIXTURE = 'partial-rotation.llm-replan'
/** When the recording's run starts: where a replay begins. */
const RUN_STARTS_AT = 3200

/** A player wired to a plain reducer, so no store or timers are involved. */
function harness(events: readonly UiEvent[] = loadFixture(FIXTURE)) {
  let state: MissionState = createInitialState()
  const counts = { pushes: 0, replaces: 0 }
  const sink: EventSink = {
    push: (batch) => {
      counts.pushes++
      state = reduceAll(batch, state)
    },
    replace: (prefix) => {
      counts.replaces++
      state = reduceAll(prefix)
    },
  }
  const snapshots: PlayerSnapshot[] = []
  const player = new FixturePlayer(sink, (snapshot) => snapshots.push(snapshot))
  player.load(events)
  return { player, events, counts, snapshots, state: () => state }
}

const prefixState = (events: readonly UiEvent[], ms: number) =>
  reduceAll(events.filter((event) => event.t <= ms))

describe('FixturePlayer', () => {
  it('loads paused at the moment the run starts, with the instruction already in', () => {
    const { player, state } = harness()
    expect(player.snapshot).toMatchObject({ status: 'paused', position: RUN_STARTS_AT, speed: 1 })
    expect(state().session?.mode).toBe('sim')
    expect(state().runOrder).toEqual(['run_1'])
    expect(state().runs['run_1'].instruction).toMatch(/take off/i)
  })

  it('starts at time zero when a log has no run', () => {
    const { player, state } = harness(loadFixture(FIXTURE).filter((event) => event.t < RUN_STARTS_AT))
    expect(player.snapshot.position).toBe(0)
    expect(state().runOrder).toEqual([])
  })

  it('does not advance while paused', () => {
    const { player } = harness()
    player.tick(10_000)
    expect(player.snapshot.position).toBe(RUN_STARTS_AT)
  })

  it('delivers events as log time passes', () => {
    const { player, events, state } = harness()
    player.play()
    player.tick(1800)
    expect(player.snapshot.position).toBe(5000)
    expect(state()).toEqual(prefixState(events, 5000))
    expect(state().runs['run_1'].phase).toBe('planning')
  })

  it('scales time by speed', () => {
    const { player } = harness()
    player.setSpeed(4)
    player.play()
    player.tick(1000)
    expect(player.snapshot.position).toBe(RUN_STARTS_AT + 4000)
  })

  it('clamps speed to its limits', () => {
    const { player } = harness()
    player.setSpeed(1000)
    expect(player.snapshot.speed).toBe(MAX_SPEED)
    player.setSpeed(0)
    expect(player.snapshot.speed).toBeGreaterThan(0)
  })

  it('reaches the same final state as reducing the whole log, then reports ended', () => {
    const { player, events, state } = harness()
    player.play()
    player.tick(1_000_000)
    expect(player.snapshot).toMatchObject({ status: 'ended', position: player.duration, index: events.length })
    expect(state()).toEqual(reduceAll(events))
  })

  it('gives the same result whether time arrives in small steps or one big step', () => {
    const stepped = harness()
    stepped.player.play()
    for (let i = 0; i < 400; i++) stepped.player.tick(100)
    const jumped = harness()
    jumped.player.play()
    jumped.player.tick(40_000)
    expect(stepped.state()).toEqual(jumped.state())
  })

  it('restarts from the moment the run starts when played after the end', () => {
    const { player, counts, state } = harness()
    player.play()
    player.tick(1_000_000)
    const replacesBefore = counts.replaces
    player.play()
    expect(player.snapshot).toMatchObject({ status: 'playing', position: RUN_STARTS_AT })
    expect(counts.replaces).toBeGreaterThan(replacesBefore)
    expect(state().runs['run_1'].phase).toBe('planning')
  })

  it('seeks forward by delivering the skipped events', () => {
    const { player, events, counts, state } = harness()
    const replacesBefore = counts.replaces
    player.seek(20_000)
    expect(state()).toEqual(prefixState(events, 20_000))
    expect(counts.replaces).toBe(replacesBefore)
  })

  it('seeks backward by rebuilding state from the log prefix', () => {
    const { player, events, counts, state } = harness()
    player.seek(20_000)
    const replacesBefore = counts.replaces
    player.seek(10_000)
    expect(counts.replaces).toBe(replacesBefore + 1)
    expect(state()).toEqual(prefixState(events, 10_000))
    expect(player.snapshot.position).toBe(10_000)
  })

  it('becomes paused again when seeking away from the end', () => {
    const { player } = harness()
    player.seek(player.duration)
    expect(player.snapshot.status).toBe('ended')
    player.seek(5_000)
    expect(player.snapshot.status).toBe('paused')
  })

  it('keeps playing across a seek', () => {
    const { player } = harness()
    player.play()
    player.seek(15_000)
    expect(player.snapshot.status).toBe('playing')
    player.tick(1000)
    expect(player.snapshot.position).toBe(16_000)
  })

  it('clamps seeks to the log', () => {
    const { player } = harness()
    player.seek(-500)
    expect(player.snapshot.position).toBe(0)
    player.seek(10_000_000)
    expect(player.snapshot.position).toBe(player.duration)
  })

  it('restart plays from the moment the run starts', () => {
    const { player } = harness()
    player.seek(15_000)
    player.restart()
    expect(player.snapshot).toMatchObject({ status: 'playing', position: RUN_STARTS_AT })
  })

  it('is inert with an empty log', () => {
    const { player } = harness([])
    expect(player.snapshot.status).toBe('idle')
    player.play()
    player.seek(100)
    player.tick(100)
    expect(player.snapshot).toMatchObject({ status: 'idle', position: 0 })
  })

  it('tags per-frame changes as ticks and everything else as control', () => {
    const reasons: string[] = []
    const player = new FixturePlayer({ push: () => {}, replace: () => {} }, (_snapshot, reason) =>
      reasons.push(reason),
    )
    player.load(loadFixture(FIXTURE))
    player.play()
    player.tick(100)
    player.pause()
    expect(reasons).toEqual(['control', 'control', 'tick', 'control'])
  })
})
