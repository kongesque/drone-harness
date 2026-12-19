import { describe, expect, it, vi } from 'vitest'
import {
  SLASH_COMMANDS,
  commandQuery,
  firstAvailable,
  isCommandAvailable,
  matchCommands,
  parseCommandLine,
  runCommand,
  stepAvailable,
} from './commands.ts'
import { safetyAvailability } from './safety.ts'

const flying = safetyAvailability(true, 'normal')
const holding = safetyAvailability(true, 'holding')
const noSession = safetyAvailability(false, 'normal')

describe('commandQuery', () => {
  it.each([
    ['/', ''],
    ['/la', 'la'],
    ['/LAND', 'land'],
  ])('reads %s as a command in progress (%s)', (text, query) => {
    expect(commandQuery(text)).toBe(query)
  })

  it.each(['', 'land', 'take off /land', '/land now', ' /land'])('does not treat %j as a command in progress', (text) => {
    expect(commandQuery(text)).toBeNull()
  })
})

describe('parseCommandLine', () => {
  it('finds the command a finished line names, ignoring what follows', () => {
    expect(parseCommandLine('/land')?.command?.name).toBe('land')
    expect(parseCommandLine('  /Land right now ')?.command?.name).toBe('land')
  })

  it('reports an unknown command by name, and ignores ordinary text', () => {
    expect(parseCommandLine('/fly')).toEqual({ name: 'fly', command: undefined })
    expect(parseCommandLine('take off')).toBeNull()
  })

  it('leaves explicit flight plans to be sent as instructions', () => {
    expect(parseCommandLine('/dsl tk(1);ld;')).toBeNull()
    expect(parseCommandLine('/DSL tk;')).toBeNull()
  })

  it('requires confirmation for a typed kill command with whitespace', () => {
    expect(parseCommandLine(' /KILL ')?.command).toMatchObject({ name: 'kill', action: 'kill', confirm: true })
  })
})

describe('matchCommands', () => {
  it('lists every command for an empty query', () => {
    expect(matchCommands('', flying).map((m) => m.command.name)).toEqual(['hover', 'resume', 'land', 'kill'])
  })

  it('matches names that contain the query, prefix matches first', () => {
    const matches = matchCommands('l', flying)
    expect(matches.map((m) => m.command.name)).toEqual(['land', 'kill'])
    expect(matches[0]).toMatchObject({ start: 0, end: 1 })
    expect(matches[1]).toMatchObject({ start: 2, end: 3 })
  })

  it('finds nothing for a query no command contains', () => {
    expect(matchCommands('zzz', flying)).toEqual([])
  })

  it('marks what cannot run in the current state', () => {
    const byName = Object.fromEntries(matchCommands('', flying).map((m) => [m.command.name, m.available]))
    expect(byName).toEqual({ hover: true, resume: false, land: true, kill: true })
    const whileHolding = Object.fromEntries(matchCommands('', holding).map((m) => [m.command.name, m.available]))
    expect(whileHolding).toEqual({ hover: false, resume: true, land: true, kill: true })
  })

  it('has nothing available without a session', () => {
    expect(matchCommands('', noSession).every((m) => !m.available)).toBe(true)
  })
})

describe('selection helpers', () => {
  it('starts on the first available match', () => {
    expect(firstAvailable(matchCommands('', holding))).toBe(1)
    expect(firstAvailable(matchCommands('', noSession))).toBe(-1)
  })

  it('steps over unavailable matches and wraps around', () => {
    const matches = matchCommands('', flying) // hover, resume (off), land, kill
    expect(stepAvailable(matches, 0, 1)).toBe(2)
    expect(stepAvailable(matches, 2, 1)).toBe(3)
    expect(stepAvailable(matches, 3, 1)).toBe(0)
    expect(stepAvailable(matches, 0, -1)).toBe(3)
  })

  it('returns -1 when nothing can run', () => {
    expect(stepAvailable(matchCommands('', noSession), 0, 1)).toBe(-1)
  })
})

describe('commands and requests', () => {
  it('only kill asks for a deliberate hold', () => {
    expect(SLASH_COMMANDS.filter((command) => command.confirm).map((command) => command.name)).toEqual(['kill'])
  })

  it('maps each command to the request it sends', () => {
    const actions = { request: vi.fn(), release: vi.fn() }
    for (const command of SLASH_COMMANDS) runCommand(command, actions)
    expect(actions.request.mock.calls).toEqual([['hold'], ['land'], ['kill']])
    expect(actions.release).toHaveBeenCalledTimes(1)
  })

  it('agrees with the safety availability rules', () => {
    const land = SLASH_COMMANDS.find((command) => command.name === 'land')!
    expect(isCommandAvailable(land, safetyAvailability(true, 'landing'))).toBe(false)
  })
})
