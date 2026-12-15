import { useEffect, useId, useLayoutEffect, useRef, useState, type KeyboardEvent } from 'react'
import { ArrowUp, Plus } from 'lucide-react'
import { sendCommand } from '@/commands/channel'
import { useHoldToConfirm } from '@/hooks/useHoldToConfirm'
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
import { snapshotNextRunConfig } from '@/lib/responseMode'
import { KILL_HOLD_MS, safetyAvailability } from '@/lib/safety'
import { cn } from '@/lib/utils'
import { COMPOSER_FRAME as FRAME, FOCUS_RING, HOVER_TRANSITION } from '@/components/ui/surface'
import { useLayoutStore } from '@/store/layout'
import { useMissionStore } from '@/store/mission'
import { continueMission } from '@/store/navigation'
import { useSafetyStore } from '@/store/safety'
import { FlightModeSwitch } from '@/components/mission/FlightModeSwitch'
import { SlashMenu } from './SlashMenu'
import { ComposerModelControl } from './StartControls'

const MAX_HEIGHT_PX = 160
const ONE_LINE_PX = 32
/** The start box is taller, with room for two lines before anything is typed. */
const TALL_EMPTY_PX = 56
/** A narrow in-run box stacks like a long message: the text on top, the controls underneath. */
const NARROW_ROW_2 = '@max-md/composer:row-start-2'
const COMMAND_NAMES = SLASH_COMMANDS.map((command) => `/${command.name}`).join(', ')

/**
 * The message box. On the new-mission page it starts a run (`run.start`); during a run it steers
 * it (`user.message`). Typing "/" opens the drone commands (hover, resume, land, kill): the safety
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
  const [reason, setReason] = useState<string | null>(null)
  const [activeName, setActiveName] = useState<string | null>(null)
  // Once the text outgrows one line the send button drops below it, like the reference. It stays
  // there until the box is empty, so the wider layout cannot flip it straight back.
  const [stackedState, setStacked] = useState(false)
  const flightMode = useLayoutStore((state) => state.flightMode)
  const field = useRef<HTMLTextAreaElement>(null)
  // The start box: the text on top, the controls in a row underneath. The in-run box is one line.
  const tall = mode === 'start'
  const menuId = useId()

  const hasSession = useMissionStore((state) => state.mission.session !== null)
  const safetyState = useMissionStore((state) => state.mission.safety.state)
  const request = useSafetyStore((store) => store.request)
  const release = useSafetyStore((store) => store.release)

  const availability = safetyAvailability(hasSession, safetyState)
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
  // It is left alone if you are using another control (scrubbing the replay, say).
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
  const canSend = text.trim().length > 0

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

    if (sending) return
    setSending(true)
    const nextRun = snapshotNextRunConfig()
    let declined: string | null
    if (continueChat) {
      declined = await continueMission(continueChat, value, nextRun)
    } else {
      const result = await sendCommand(
        mode === 'start'
          ? {
              type: 'run.start',
              instruction: value,
              strategy: 'llm_replan',
              mode: flightMode,
              model: nextRun.model,
              thinking: nextRun.thinking,
            }
          : { type: 'user.message', text: value, model: nextRun.model, thinking: nextRun.thinking },
      )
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
        if (!match) setReason('No command is available right now.')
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
        !tall && (stacked ? 'col-start-1 row-start-2' : `col-start-1 row-start-1 ${NARROW_ROW_2}`),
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
        !tall && (stacked ? 'col-span-4 row-start-1' : 'col-start-2 row-start-1 @max-md/composer:col-span-full'),
      )}
    />
  )

  const model = <ComposerModelControl mode={mode} />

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
        !tall && (stacked ? 'col-start-4 row-start-2' : `col-start-4 row-start-1 ${NARROW_ROW_2}`),
        canSend ? 'bg-primary text-primary-foreground hover:bg-primary/85' : 'bg-muted text-muted-foreground',
      )}
    >
      <ArrowUp className="size-4" aria-hidden />
    </button>
  )

  return (
    <div className="@container/composer relative">
      {menuOpen && (
        <SlashMenu
          id={menuId}
          matches={matches}
          activeIndex={activeIndex}
          holdProgress={hold.progress}
          holdBind={hold.bind}
          onPick={execute}
          onHover={(index) => setActiveName(matches[index].command.name)}
        />
      )}
      {tall ? (
        <div className={cn(FRAME, 'flex flex-col gap-2 p-2')}>
          {textarea}
          {/* On a narrow box the model control and Send wrap to their own line, at full size. */}
          <div className="flex flex-wrap items-center gap-2">
            <div className="flex items-center gap-2">
              {plus}
              <FlightModeSwitch />
            </div>
            <div className="ml-auto flex max-w-full min-w-0 items-center justify-end gap-2">
              {model}
              {send}
            </div>
          </div>
        </div>
      ) : (
        <div
          className={cn(
            FRAME,
            'grid grid-cols-[auto_minmax(0,1fr)_minmax(0,auto)_auto] items-center gap-x-2 p-2',
            stacked ? 'gap-y-1' : '@max-md/composer:gap-y-1',
          )}
        >
          {plus}
          {textarea}
          <div
            className={cn(
              'flex min-w-0 justify-end',
              stacked
                ? 'col-span-2 col-start-2 row-start-2'
                : `col-start-3 row-start-1 @max-md/composer:col-span-2 @max-md/composer:col-start-2 ${NARROW_ROW_2}`,
            )}
          >
            {model}
          </div>
          {send}
        </div>
      )}
      {reason && (
        <p role="status" className="px-4 pt-2 text-xs text-text-secondary">
          {reason}
        </p>
      )}
    </div>
  )
}
