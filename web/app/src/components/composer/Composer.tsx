import { useEffect, useId, useLayoutEffect, useRef, useState, type KeyboardEvent } from 'react'
import { ArrowUp, Plus } from 'lucide-react'
import { sendCommand } from '@/commands/channel'
import { useHoldToConfirm } from '@/hooks/useHoldToConfirm'
import { useReason } from '@/hooks/useReason'
import {
  SLASH_COMMANDS,
  commandQuery,
  firstAvailable,
  isCommandAvailable,
  matchCommands,
  parseCommandLine,
  runCommand,
  stepAvailable,
  type SlashCommand,
} from '@/lib/commands'
import { KILL_HOLD_MS, safetyAvailability } from '@/lib/safety'
import { cn } from '@/lib/utils'
import { COMPOSER_FRAME as FRAME, FOCUS_RING, HOVER_TRANSITION } from '@/components/ui/surface'
import { activeRun } from '@/lib/status'
import { modelChoice } from '@/store/layout'
import { startRun, useLiveStore } from '@/store/live'
import { useMissionStore } from '@/store/mission'
import { continueMission } from '@/store/navigation'
import { useSafetyStore } from '@/store/safety'
import { FlightModeSwitch } from '@/components/mission/FlightModeSwitch'
import { SlashMenu } from './SlashMenu'
import { ModelPicker } from './StartControls'

const MAX_HEIGHT_PX = 160
const ONE_LINE_PX = 32
/** The start box is taller, with room for two lines before anything is typed. */
const TALL_EMPTY_PX = 56
const COMMAND_NAMES = SLASH_COMMANDS.map((command) => `/${command.name}`).join(', ')

/**
 * The message box. On the new-mission page it starts a run (`run.start`); in a mission it answers
 * the agent's question or gives the next instruction (`user.message`). Typing "/" opens the drone commands (hover, start, land, kill): the safety
 * controls live here, as requests, never as buttons. It only sends requests: if the channel
 * declines, the text stays and the reason is shown underneath. Enter sends and Shift+Enter adds a
 * line. Esc is deliberately not used for the menu: Esc always means Hold.
 */
export function Composer({
  mode,
  placeholder,
  autoFocus,
  focusWhen,
  continueChat,
}: {
  mode: 'start' | 'steer'
  placeholder: string
  autoFocus?: boolean
  /** Moves the cursor into the box when this turns true (a run finishing), unless you are busy elsewhere. */
  focusWhen?: boolean
  /**
   * An earlier saved mission (its id), shown as it was saved. An instruction continues it: the
   * server makes it current again, then flies the instruction as its next run (continueMission).
   */
  continueChat?: string
}) {
  const [text, setText] = useState('')
  const [reason, setReason] = useReason()
  const [activeName, setActiveName] = useState<string | null>(null)
  // Once the text outgrows one line the send button drops below it, like the reference. It stays
  // there until the box is empty, so the wider layout cannot flip it straight back.
  const [stackedState, setStacked] = useState(false)
  const field = useRef<HTMLTextAreaElement>(null)
  // The start box: the text on top, the controls in a row underneath. The in-run box is one line.
  const tall = mode === 'start'
  const menuId = useId()

  const hasSession = useMissionStore((state) => state.mission.session !== null)
  const safetyState = useMissionStore((state) => state.mission.safety.state)
  const request = useSafetyStore((store) => store.request)
  const release = useSafetyStore((store) => store.release)

  const live = useLiveStore((state) => state.active)
  // Without a flight server nothing can be sent, which the page says already.
  const offline = useLiveStore((state) => state.available === false)
  const escHovers = useMissionStore((state) => activeRun(state.mission) !== undefined)

  const availability = safetyAvailability(hasSession, safetyState, live)
  const query = commandQuery(text)
  const matches = query === null ? [] : matchCommands(query, availability)
  const menuOpen = matches.length > 0
  const chosen = matches.findIndex((match) => match.command.name === activeName && match.available)
  const activeIndex = chosen >= 0 ? chosen : firstAvailable(matches)

  const execute = (command: SlashCommand) => {
    runCommand(command, { request, release })
    setText('')
    setStacked(false)
    setReason(null)
    setActiveName(null)
  }

  const kill = SLASH_COMMANDS.find((command) => command.action === 'kill')!
  const hold = useHoldToConfirm(KILL_HOLD_MS, () => {
    if (isCommandAvailable(kill, availability)) execute(kill)
  })

  // When a run finishes the next thing you do is write the next instruction, so the cursor is there.
  // It is left alone if you are using another control.
  useEffect(() => {
    if (focusWhen && document.activeElement === document.body) field.current?.focus()
  }, [focusWhen])

  // Grow with the text, up to a limit, then scroll.
  useLayoutEffect(() => {
    const element = field.current
    if (!element) return
    element.style.height = 'auto'
    // An empty box is one line even when a long placeholder wraps on a narrow screen.
    // A placeholder that wraps on a narrow screen must not bring a scrollbar with it.
    element.style.overflowY = text === '' ? 'hidden' : ''
    element.style.height =
      text === '' ? `${tall ? TALL_EMPTY_PX : ONE_LINE_PX}px` : `${Math.min(element.scrollHeight, MAX_HEIGHT_PX)}px`
  }, [text, tall])

  const stacked = stackedState && text !== ''
  const canSend = text.trim().length > 0 && !offline

  // The plus button opens the drone commands: it types the "/" that opens the list.
  const openCommands = () => {
    if (text === '') setText('/')
    field.current?.focus()
  }

  const [sending, setSending] = useState(false)

  const submit = async () => {
    const value = text.trim()
    if (!value) return

    const parsed = parseCommandLine(value)
    if (parsed) {
      if (!parsed.command) {
        setReason(`Unknown command /${parsed.name}. Try ${COMMAND_NAMES}.`)
      } else if (!isCommandAvailable(parsed.command, availability)) {
        setReason(`/${parsed.command.name} is not available right now.`)
      } else if (parsed.command.confirm) {
        setReason(`Hold Enter for a second to run /${parsed.name}.`)
      } else {
        execute(parsed.command)
      }
      return
    }

    if (sending || offline) return
    setSending(true)
    let declined: string | null
    if (continueChat) {
      declined = await continueMission(continueChat, value)
    } else if (mode === 'start') {
      declined = await startRun(value)
    } else {
      const result = await sendCommand({ type: 'user.message', text: value, ...modelChoice() })
      declined = result && !result.accepted ? (result.reason ?? 'The request was not sent.') : null
    }
    setSending(false)
    if (declined) {
      setReason(declined)
      return
    }
    setText('')
    setStacked(false)
    setReason(null)
  }

  const onKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (menuOpen) {
      if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
        event.preventDefault()
        hold.cancel()
        const next = stepAvailable(matches, Math.max(activeIndex, 0), event.key === 'ArrowDown' ? 1 : -1)
        if (next >= 0) setActiveName(matches[next].command.name)
        return
      }
      if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
        event.preventDefault()
        const match = matches[activeIndex]
        if (!match) setReason(`/${matches[0].command.name} is not available right now.`)
        else if (match.command.confirm) hold.bind.onKeyDown(event)
        else execute(match.command)
        return
      }
    }
    if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault()
      const command = parseCommandLine(text)?.command
      if (command?.confirm && isCommandAvailable(command, availability)) hold.bind.onKeyDown(event)
      else void submit()
    }
  }

  const plus = (
    <button
      type="button"
      onMouseDown={(event) => event.preventDefault()}
      onClick={openCommands}
      aria-label="Drone commands"
      title="Drone commands"
      className={cn(
        'grid size-8 shrink-0 place-items-center rounded-full bg-muted text-text-secondary hover:bg-accent hover:text-foreground',
        HOVER_TRANSITION,
        FOCUS_RING,
        stacked ? 'col-start-1 row-start-2' : 'col-start-1 row-start-1',
      )}
    >
      <Plus className="size-4" aria-hidden />
    </button>
  )

  const textarea = (
    <textarea
      ref={field}
      rows={1}
      autoFocus={autoFocus}
      value={text}
      placeholder={placeholder}
      role="combobox"
      aria-expanded={menuOpen}
      aria-controls={menuOpen ? menuId : undefined}
      aria-activedescendant={menuOpen && activeIndex >= 0 ? `${menuId}-${matches[activeIndex].command.name}` : undefined}
      aria-label={mode === 'start' ? 'Instruction for the drone' : 'Message to the run'}
      onChange={(event) => {
        hold.cancel()
        setText(event.target.value)
        setReason(null)
        if (!event.target.value) setStacked(false)
        else if (event.target.scrollHeight > ONE_LINE_PX) setStacked(true)
      }}
      onKeyDown={onKeyDown}
      onKeyUp={hold.bind.onKeyUp}
      onBlur={hold.bind.onBlur}
      className={cn(
        'scrollbar-quiet max-h-40 resize-none bg-transparent py-0 text-sm outline-none placeholder:text-muted-foreground',
        // The text starts 16 px in from the frame's edge in both boxes (8 px frame + 8 px here).
        tall ? 'min-h-14 px-2 pt-2 leading-6' : 'min-h-8 px-2 leading-8',
        !tall && (stacked ? 'col-span-4 row-start-1' : 'col-start-2 row-start-1'),
      )}
    />
  )

  // A model's full name can be long: it takes the room that is left, and ends in dots.
  const model = (
    <div
      className={cn(
        'min-w-0 sm:max-w-64',
        tall ? 'ml-auto' : stacked ? 'col-start-3 row-start-2 max-w-56' : 'col-start-3 row-start-1 max-w-24',
      )}
    >
      <ModelPicker />
    </div>
  )

  const send = (
    <button
      type="button"
      onClick={() => void submit()}
      disabled={!canSend || sending}
      aria-label="Send"
      className={cn(
        'grid size-8 shrink-0 place-items-center rounded-full',
        HOVER_TRANSITION,
        FOCUS_RING,
        stacked ? 'col-start-4 row-start-2' : 'col-start-4 row-start-1',
        canSend ? 'bg-primary text-primary-foreground hover:bg-primary/85' : 'bg-muted text-muted-foreground',
      )}
    >
      <ArrowUp className="size-4" aria-hidden />
    </button>
  )

  return (
    <div className="relative">
      {menuOpen && (
        <SlashMenu
          id={menuId}
          matches={matches}
          activeIndex={activeIndex}
          holdProgress={hold.progress}
          holdBind={hold.bind}
          escHovers={escHovers}
          onPick={execute}
          onHover={(index) => setActiveName(matches[index].command.name)}
        />
      )}
      {tall ? (
        <div className={cn(FRAME, 'flex flex-col gap-2 p-2')}>
          {textarea}
          {/* Closer on a phone, where the row is full. */}
          <div className="flex items-center gap-1 sm:gap-2">
            {plus}
            {/* 4 px taller than the round buttons; its pill is their height, so the row stays theirs. */}
            <FlightModeSwitch className="-my-0.5 shrink-0" />
            {model}
            {send}
          </div>
        </div>
      ) : (
        <div
          className={cn(
            FRAME,
            'grid grid-cols-[auto_1fr_auto_auto] items-center gap-x-2 p-2',
            stacked && 'gap-y-1',
          )}
        >
          {plus}
          {textarea}
          {model}
          {send}
        </div>
      )}
      {reason && (
        <p role="status" className={cn('px-4 pt-2 text-xs text-text-secondary', tall && 'text-center')}>
          {reason}
        </p>
      )}
    </div>
  )
}
