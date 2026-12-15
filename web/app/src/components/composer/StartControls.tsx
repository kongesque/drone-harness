import { ChevronDown, Settings } from 'lucide-react'
import { requestHoldIfPossible } from '@/hooks/useEscapeHold'
import { Button } from '@/components/ui/button'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import { modelName } from '@/lib/models'
import { useComposerModel } from '@/lib/responseMode'
import { cn } from '@/lib/utils'
import { useLayoutStore, type ResponseMode } from '@/store/layout'
import { useMissionStore } from '@/store/mission'

const TRIGGER = 'min-w-0 shrink gap-1 rounded-full pr-2 pl-3 font-normal'

const MODES: readonly { value: ResponseMode; label: string; detail: string }[] = [
  { value: 'instant', label: 'Instant', detail: 'Plans right away' },
  { value: 'thinking', label: 'Thinking', detail: 'Reasons longer before planning' },
]

function openModelSettings() {
  useLayoutStore.setState({ settingsOpen: true, settingsPage: 'models' })
}

/** A run keeps the model it started with, even when the active provider changes. */
export function ModelLabel() {
  const model = useMissionStore((state) => state.mission.runs[state.mission.runOrder.at(-1) ?? '']?.model?.id)
  if (!model) return null
  return (
    <span title={modelName(model)} className="block max-w-40 min-w-0 truncate px-3 leading-8 text-text-secondary">
      {modelName(model)}
    </span>
  )
}

export function ModelSettingsButton({
  sessionConnected,
  modelId,
}: {
  sessionConnected?: boolean
  modelId?: string
} = {}) {
  const storeHasSession = useMissionStore((state) => state.mission.session !== null)
  const storeModel = useMissionStore((state) => state.mission.session?.model?.id)
  const hasSession = sessionConnected ?? storeHasSession
  const model = modelId !== undefined ? modelId : storeModel
  const displayName = model ? modelName(model) : null
  const needsSetup = hasSession && !displayName
  return (
    <Button
      variant="ghost"
      aria-label={displayName ? `Open settings for ${displayName}` : 'Set up model provider'}
      title={displayName ? `${displayName} · Open model settings` : 'Set up model provider in Settings → Models'}
      className="min-w-0 max-w-44 shrink gap-1.5 rounded-full pr-2 pl-3 font-normal"
      onClick={openModelSettings}
    >
      {needsSetup && <span className="size-1.5 shrink-0 rounded-full bg-warn" aria-hidden />}
      <span className="truncate">{displayName ?? 'Set up model'}</span>
      <ChevronDown className="size-3.5 text-muted-foreground" aria-hidden />
    </Button>
  )
}

/**
 * Instant or Thinking for the next request, as one quiet pill in the message box. The menu names
 * the model the choice applies to and links to its settings. It only changes later requests: a
 * run keeps the mode it was sent with.
 */
export function ResponseModePicker({
  modelId,
  mode: modeProp,
  onModeChange,
  className,
}: {
  modelId?: string
  mode?: ResponseMode
  onModeChange?: (mode: ResponseMode) => void
  className?: string
} = {}) {
  const storeMode = useLayoutStore((state) => state.responseMode)
  const setStoreMode = useLayoutStore((state) => state.setResponseMode)
  const storeModel = useMissionStore((state) => state.mission.session?.model?.id)
  const mode = modeProp ?? storeMode
  const setMode = onModeChange ?? setStoreMode
  const model = modelId ?? storeModel
  const label = MODES.find((option) => option.value === mode)?.label ?? 'Instant'

  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button
          variant="ghost"
          aria-label={`Response mode: ${label}`}
          title={model ? `${modelName(model)} · ${label}` : label}
          className={cn(TRIGGER, className)}
        >
          <span className="truncate">{label}</span>
          <ChevronDown className="size-3.5 shrink-0 text-muted-foreground" aria-hidden />
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent
        align="end"
        side="top"
        className="w-60 max-w-[calc(100vw-2rem)]"
        onEscapeKeyDown={(event) => {
          if (requestHoldIfPossible()) event.preventDefault()
        }}
      >
        {model && <DropdownMenuLabel className="truncate">{modelName(model)}</DropdownMenuLabel>}
        <DropdownMenuRadioGroup value={mode} onValueChange={(value) => setMode(value as ResponseMode)}>
          {MODES.map((option) => (
            <DropdownMenuRadioItem key={option.value} value={option.value} className="py-1.5">
              <span className="flex min-w-0 flex-col">
                <span>{option.label}</span>
                <span className="text-xs text-muted-foreground">{option.detail}</span>
              </span>
            </DropdownMenuRadioItem>
          ))}
        </DropdownMenuRadioGroup>
        <DropdownMenuSeparator />
        <DropdownMenuItem onSelect={openModelSettings}>
          <Settings className="text-muted-foreground" aria-hidden />
          Model settings
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  )
}

/**
 * The model control in the message box. A model with Thinking mode gets the response mode
 * picker, in both boxes, since a follow-up starts the next run too. Otherwise the start box keeps
 * the model button (or "Set up model") and the in-run box names the run's model.
 */
export function ComposerModelControl({ mode }: { mode: 'start' | 'steer' }) {
  const model = useComposerModel()
  if (model?.supportsThinking) return <ResponseModePicker modelId={model.id} />
  return mode === 'start' ? <ModelSettingsButton /> : <ModelLabel />
}
