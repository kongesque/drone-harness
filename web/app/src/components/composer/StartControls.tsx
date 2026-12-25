import { Fragment } from 'react'
import { ChevronDown } from 'lucide-react'
import type { ThinkingEffort } from '@/events/types'
import { requestHoldIfPossible } from '@/hooks/useEscapeHold'
import { levelLabel, nextModel, offered, shortName } from '@/lib/models'
import { cn } from '@/lib/utils'
import { usePhone } from '@/lib/viewport'
import { FOCUS_RING, HOVER_TRANSITION } from '@/components/ui/surface'
import { useLayoutStore } from '@/store/layout'
import { useModelsStore } from '@/store/models'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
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

/** A choice with its check in front, so the names line up whether or not they are checked. */
const CHOICE =
  'pr-3 [&>[data-slot=dropdown-menu-radio-item-indicator]]:right-auto [&>[data-slot=dropdown-menu-radio-item-indicator]]:left-3'

/** Esc is Hold: it must reach the drone even with the menu open. */
function holdOnEscape(event: KeyboardEvent) {
  if (requestHoldIfPossible()) event.preventDefault()
}

const BUTTON = cn(
  'group flex h-8 min-w-0 items-center gap-1 rounded-full pr-2 pl-3 text-xs whitespace-nowrap text-text-secondary hover:bg-accent hover:text-foreground data-[state=open]:bg-accent data-[state=open]:text-foreground',
  HOVER_TRANSITION,
  FOCUS_RING,
)

/**
 * The model and thinking level for the next request, follow-ups included, in one menu: the models
 * turned on in Settings, and only the levels the model has. Both start at the server's setting.
 * Nothing shows without a server; with no model at all, the way to add one does.
 */
export function ModelPicker() {
  const setup = useModelsStore((state) => state.setup)
  const load = useModelsStore((state) => state.load)
  const modelChoice = useLayoutStore((state) => state.model)
  const thinkingChoice = useLayoutStore((state) => state.thinking)
  const setModel = useLayoutStore((state) => state.setModel)
  const setThinking = useLayoutStore((state) => state.setThinking)
  const openSettings = useLayoutStore((state) => state.openSettings)
  const phone = usePhone()
  if (!setup) return null

  const next = nextModel(setup, modelChoice, thinkingChoice)
  if (!next) {
    return (
      <button type="button" className={cn(BUTTON, 'pr-3')} onClick={() => openSettings('models')}>
        Add a model
      </button>
    )
  }

  const { model, thinking } = next
  const providers = offered(setup)
  const levels = model.thinking.length > 1 && (
    <DropdownMenuRadioGroup value={thinking} onValueChange={(value) => setThinking(value as ThinkingEffort)}>
      {model.thinking.map((level) => (
        <DropdownMenuRadioItem key={level} value={level} inset className={CHOICE}>
          {levelLabel(level, model.thinking)}
        </DropdownMenuRadioItem>
      ))}
    </DropdownMenuRadioGroup>
  )

  return (
    <DropdownMenu onOpenChange={(open) => open && void load()}>
      <DropdownMenuTrigger aria-label={`Model: ${model.name}`} title={model.name} className={BUTTON}>
        <span className="max-w-24 truncate sm:max-w-44">{shortName(model)}</span>
        <ChevronDown
          className="size-3.5 shrink-0 transition-transform duration-200 ease-soft motion-reduce:transition-none group-data-[state=open]:rotate-180"
          aria-hidden
        />
      </DropdownMenuTrigger>
      {/* 16 px: the button sits 8 px inside the message box, and menus clear the box by 8 px. */}
      <DropdownMenuContent
        align="end"
        sideOffset={16}
        collisionPadding={8}
        className="scrollbar-quiet w-auto max-w-80 min-w-52"
        onEscapeKeyDown={holdOnEscape}
      >
        <DropdownMenuRadioGroup value={model.id} onValueChange={setModel}>
          {providers.map((provider) => (
            <Fragment key={provider.id}>
              {providers.length > 1 && <DropdownMenuLabel inset>{provider.name}</DropdownMenuLabel>}
              {provider.models.map((option) => (
                <DropdownMenuRadioItem key={option.id} value={option.id} inset className={CHOICE}>
                  <span className="truncate">{option.name}</span>
                </DropdownMenuRadioItem>
              ))}
            </Fragment>
          ))}
        </DropdownMenuRadioGroup>
        <DropdownMenuSeparator />
        {levels && phone && (
          <>
            <DropdownMenuLabel inset>Thinking</DropdownMenuLabel>
            {levels}
            <DropdownMenuSeparator />
          </>
        )}
        {levels && !phone && (
          <DropdownMenuSub>
            <DropdownMenuSubTrigger inset>Thinking</DropdownMenuSubTrigger>
            <DropdownMenuPortal>
              {/* Clear of the parent's edge, with its first row level with the row that opens it. */}
              <DropdownMenuSubContent sideOffset={9} alignOffset={-5} collisionPadding={8} className="min-w-36" onEscapeKeyDown={holdOnEscape}>
                {levels}
              </DropdownMenuSubContent>
            </DropdownMenuPortal>
          </DropdownMenuSub>
        )}
        <DropdownMenuItem inset onSelect={() => openSettings('models')}>
          Manage models
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  )
}
