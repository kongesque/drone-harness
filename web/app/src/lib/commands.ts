import type { SafetyAvailability } from './safety.ts'

/**
 * Drone commands typed into the message box with a leading slash. They are the safety controls:
 * the same requests the old buttons sent, nothing more. Matching and availability live here, away
 * from React, so they can be tested.
 */

export type CommandAction = 'hold' | 'release' | 'land' | 'kill'

export interface SlashCommand {
  name: string
  description: string
  action: CommandAction
  /** Cannot be undone, so it needs a one-second press and hold of Enter instead of a single press. */
  confirm?: boolean
}

export const SLASH_COMMANDS: readonly SlashCommand[] = [
  { name: 'hover', description: 'Hold position and pause the mission', action: 'hold' },
  { name: 'resume', description: 'Continue the mission after a hover', action: 'release' },
  { name: 'land', description: 'Land now', action: 'land' },
  { name: 'kill', description: 'Cut the motors', action: 'kill', confirm: true },
]

/** The text after the slash while the user is still typing a command name; null otherwise. */
export function commandQuery(text: string): string | null {
  return /^\/\S*$/.test(text) ? text.slice(1).toLowerCase() : null
}

/**
 * Lines that start with a slash but are instructions, not drone commands: `/dsl tk(1);ld;` sends
 * an explicit flight plan to the backend, which flies it without asking the LLM.
 */
export const INSTRUCTION_PREFIXES: readonly string[] = ['dsl']

/** The command a finished line names, such as "/land" or "/land now", if any. */
export function parseCommandLine(text: string): { name: string; command: SlashCommand | undefined } | null {
  const match = /^\/(\S*)/.exec(text.trim())
  if (!match) return null
  const name = match[1].toLowerCase()
  if (INSTRUCTION_PREFIXES.includes(name)) return null
  return { name, command: SLASH_COMMANDS.find((command) => command.name === name) }
}

export function isCommandAvailable(command: SlashCommand, availability: SafetyAvailability): boolean {
  switch (command.action) {
    case 'hold':
      return availability.hold
    case 'release':
      return availability.release
    case 'land':
      return availability.land
    case 'kill':
      return availability.kill
  }
}

export interface CommandMatch {
  command: SlashCommand
  /** Where the typed letters fall in the name, for highlighting. */
  start: number
  end: number
  available: boolean
}

/** Commands whose name contains the query, names that start with it first. An empty query lists all. */
export function matchCommands(query: string, availability: SafetyAvailability): CommandMatch[] {
  const matches: CommandMatch[] = []
  for (const command of SLASH_COMMANDS) {
    const start = command.name.indexOf(query)
    if (start === -1) continue
    matches.push({
      command,
      start,
      end: start + query.length,
      available: isCommandAvailable(command, availability),
    })
  }
  return matches.sort((a, b) => Number(a.start > 0) - Number(b.start > 0))
}

/** Index of the first match that can run now, or -1. */
export function firstAvailable(matches: readonly CommandMatch[]): number {
  return matches.findIndex((match) => match.available)
}

/** The next (or previous) available match, wrapping around; -1 when none can run. */
export function stepAvailable(matches: readonly CommandMatch[], from: number, direction: 1 | -1): number {
  for (let i = 1; i <= matches.length; i++) {
    const index = (from + direction * i + matches.length * i) % matches.length
    if (matches[index]?.available) return index
  }
  return -1
}

export interface CommandActions {
  request: (action: 'hold' | 'land' | 'kill') => void
  release: () => void
}

/** Sends the request the command stands for. */
export function runCommand(command: SlashCommand, actions: CommandActions): void {
  if (command.action === 'release') actions.release()
  else actions.request(command.action)
}
