import { ChevronDown, Settings } from 'lucide-react'
import { useState } from 'react'
import { requestHoldIfPossible } from '@/hooks/useEscapeHold'
import { Button } from '@/components/ui/button'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { FOCUS_RING } from '@/components/ui/surface'
import { modelName } from '@/lib/models'
import { useComposerModel } from '@/lib/responseMode'
import { cn } from '@/lib/utils'
import { useLayoutStore, type ResponseMode } from '@/store/layout'
import { useMissionStore } from '@/store/mission'

const TRIGGER = 'min-w-0 shrink gap-1 rounded-full pr-2 pl-3 font-normal'

const MODES: readonly { value: ResponseMode; label: string }[] = [
  { value: 'instant', label: 'Instant' },
  { value: 'low', label: 'Low' },
  { value: 'high', label: 'High' },
  { value: 'max', label: 'Max' },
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
 * A stepped slider in the message box. A run keeps the effort selected when it was sent.
 */
export function ResponseModePicker({
  modelId,
  mode,
  onModeChange,
}: {
  modelId: string
  mode: ResponseMode
  onModeChange: (mode: ResponseMode) => void
}) {
  const [open, setOpen] = useState(false)
  const index = Math.max(0, MODES.findIndex((option) => option.value === mode))
  const label = MODES[index].label
  const buttonText = index === 0 ? label : `Thinking · ${label}`

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <Button
          variant="ghost"
          aria-label={`Thinking effort: ${label}`}
          title={`${modelName(modelId)} · ${buttonText}`}
          className={TRIGGER}
        >
          <span className="truncate">{buttonText}</span>
          <ChevronDown className="size-3.5 shrink-0 text-muted-foreground" aria-hidden />
        </Button>
      </PopoverTrigger>
      <PopoverContent
        align="end"
        side="top"
        aria-label="Thinking effort"
        className="w-60 gap-2 p-3"
        onEscapeKeyDown={(event) => {
          if (requestHoldIfPossible()) event.preventDefault()
        }}
        onCloseAutoFocus={(event) => {
          if (useLayoutStore.getState().settingsOpen) event.preventDefault()
        }}
      >
        <p className="truncate text-xs text-muted-foreground" title={modelName(modelId)}>{modelName(modelId)}</p>
        <div>
          <div className="px-2.5">
            <input
              type="range"
              min={0}
              max={MODES.length - 1}
              step={1}
              value={index}
              onChange={(event) => onModeChange(MODES[event.currentTarget.valueAsNumber].value)}
              aria-label="Thinking effort"
              aria-valuetext={label}
              className={cn('block h-8 w-full rounded-row accent-foreground [color-scheme:light] dark:[color-scheme:dark]', FOCUS_RING)}
            />
          </div>
          <div aria-hidden className="flex justify-between gap-1 text-xs">
            {MODES.map((option) => (
              <span key={option.value} className={option.value === MODES[index].value ? 'font-medium' : 'text-muted-foreground'}>
                {option.label}
              </span>
            ))}
          </div>
        </div>
        <Button
          variant="ghost"
          className="-ml-2 self-start font-normal"
          onClick={() => {
            setOpen(false)
            openModelSettings()
          }}
        >
          <Settings className="text-muted-foreground" aria-hidden /> Model settings
        </Button>
      </PopoverContent>
    </Popover>
  )
}

/**
 * The model control in the message box. A model with Thinking mode gets the response mode
 * picker, in both boxes, since a follow-up starts the next run too. Otherwise the start box keeps
 * the model button (or "Set up model") and the in-run box names the run's model.
 */
export function ComposerModelControl({ mode }: { mode: 'start' | 'steer' }) {
  const model = useComposerModel()
  const responseMode = useLayoutStore((state) => state.responseMode)
  const setResponseMode = useLayoutStore((state) => state.setResponseMode)
  if (model?.supportsThinking) {
    return <ResponseModePicker modelId={model.id} mode={responseMode} onModeChange={setResponseMode} />
  }
  return mode === 'start' ? <ModelSettingsButton /> : <ModelLabel />
}
