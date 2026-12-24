import { ChevronDown } from 'lucide-react'
import type { ThinkingEffort } from '@/events/types'
import { requestHoldIfPossible } from '@/hooks/useEscapeHold'
import { MODELS } from '@/lib/models'
import { cn } from '@/lib/utils'
import { usePhone } from '@/lib/viewport'
import { FOCUS_RING, HOVER_TRANSITION } from '@/components/ui/surface'
import { useLayoutStore } from '@/store/layout'
import { useLiveStore } from '@/store/live'
import { useMissionStore } from '@/store/mission'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuLabel,
  DropdownMenuPortal,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuSeparator,
  DropdownMenuSub,
  DropdownMenuSubContent,
  DropdownMenuSubTrigger,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'

const LEVELS: readonly { value: ThinkingEffort; label: string }[] = [
  { value: 'instant', label: 'Instant' },
  { value: 'low', label: 'Low' },
  { value: 'high', label: 'High' },
  { value: 'max', label: 'Max' },
]

/** A choice with its check in front, so the names line up whether or not they are checked. */
const CHOICE =
  'pr-3 [&>[data-slot=dropdown-menu-radio-item-indicator]]:right-auto [&>[data-slot=dropdown-menu-radio-item-indicator]]:left-3'

/** Esc is Hold: it must reach the drone even with the menu open. */
function holdOnEscape(event: KeyboardEvent) {
  if (requestHoldIfPossible()) event.preventDefault()
}

/**
 * The model and thinking level for the next request, follow-ups included, in one menu. Both start
 * at the server's setting. Nothing shows when there is no server or no LLM.
 */
export function ModelPicker() {
  const serverModel = useMissionStore((state) => state.mission.session?.model?.id)
  const sessionThinking = useMissionStore((state) => state.mission.session?.thinking)
  const liveThinking = useLiveStore((state) => state.serverThinking)
  const modelChoice = useLayoutStore((state) => state.model)
  const thinkingChoice = useLayoutStore((state) => state.thinking)
  const setModel = useLayoutStore((state) => state.setModel)
  const setThinking = useLayoutStore((state) => state.setThinking)
  const phone = usePhone()
  if (!serverModel) return null

  const model = modelChoice ?? serverModel
  // A server set up with a model of its own still lists it.
  const models = MODELS.some((option) => option.id === serverModel)
    ? MODELS
    : [...MODELS, { id: serverModel, name: serverModel, short: serverModel }]
  const current = models.find((option) => option.id === model)
  const name = current?.name ?? model
  // A saved mission's log says nothing about thinking, so the running server's default stands in.
  const serverThinking = sessionThinking ?? liveThinking

  const levels = serverThinking && (
    <DropdownMenuRadioGroup
      value={thinkingChoice ?? serverThinking}
      onValueChange={(value) => setThinking(value as ThinkingEffort)}
    >
      {LEVELS.map((level) => (
        <DropdownMenuRadioItem key={level.value} value={level.value} inset className={CHOICE}>
          {level.label}
        </DropdownMenuRadioItem>
      ))}
    </DropdownMenuRadioGroup>
  )

  return (
    <DropdownMenu>
      <DropdownMenuTrigger
        aria-label={`Model: ${name}`}
        title={name}
        className={cn(
          'group flex h-8 items-center gap-1 rounded-full pr-2 pl-3 text-xs whitespace-nowrap text-text-secondary hover:bg-accent hover:text-foreground data-[state=open]:bg-accent data-[state=open]:text-foreground',
          HOVER_TRANSITION,
          FOCUS_RING,
        )}
      >
        {current?.short ?? model}
        <ChevronDown
          className="size-3.5 transition-transform duration-200 ease-soft motion-reduce:transition-none group-data-[state=open]:rotate-180"
          aria-hidden
        />
      </DropdownMenuTrigger>
      {/* 16 px: the button sits 8 px inside the message box, and menus clear the box by 8 px. */}
      <DropdownMenuContent align="end" sideOffset={16} collisionPadding={8} className="w-auto min-w-52" onEscapeKeyDown={holdOnEscape}>
        <DropdownMenuRadioGroup value={model} onValueChange={setModel}>
          {models.map((option) => (
            <DropdownMenuRadioItem key={option.id} value={option.id} inset className={CHOICE}>
              {option.name}
            </DropdownMenuRadioItem>
          ))}
        </DropdownMenuRadioGroup>
        {levels && <DropdownMenuSeparator />}
        {levels && phone && (
          <>
            <DropdownMenuLabel inset>Thinking level</DropdownMenuLabel>
            {levels}
          </>
        )}
        {levels && !phone && (
          <DropdownMenuSub>
            <DropdownMenuSubTrigger inset>Thinking level</DropdownMenuSubTrigger>
            <DropdownMenuPortal>
              {/* Clear of the parent's edge, with its first row level with the row that opens it. */}
              <DropdownMenuSubContent sideOffset={9} alignOffset={-5} collisionPadding={8} className="min-w-36" onEscapeKeyDown={holdOnEscape}>
                {levels}
              </DropdownMenuSubContent>
            </DropdownMenuPortal>
          </DropdownMenuSub>
        )}
      </DropdownMenuContent>
    </DropdownMenu>
  )
}
