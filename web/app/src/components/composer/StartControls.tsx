import { Check, ChevronDown, Settings } from 'lucide-react'
import { useState } from 'react'
import { requestHoldIfPossible } from '@/hooks/useEscapeHold'
import { Button } from '@/components/ui/button'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { HOVER_TRANSITION, MENU_ITEM } from '@/components/ui/surface'
import { modelName } from '@/lib/models'
import { useResolvedComposerModel, type ComposerModelSelection } from '@/lib/responseMode'
import { cn } from '@/lib/utils'
import { useLayoutStore, type ResponseMode } from '@/store/layout'
import { useMissionStore } from '@/store/mission'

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
    <span title={modelName(model)} className="block max-w-44 min-w-0 truncate px-3 leading-8 text-text-secondary">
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
      className="max-w-full min-w-0 shrink gap-1.5 rounded-full pr-2 pl-3 font-normal sm:max-w-60"
      onClick={openModelSettings}
    >
      {needsSetup && <span className="size-1.5 shrink-0 rounded-full bg-warn" aria-hidden />}
      <span className="min-w-0 truncate">{displayName ?? 'Set up model'}</span>
      <ChevronDown className="size-3.5 shrink-0 text-muted-foreground" aria-hidden />
    </Button>
  )
}

/**
 * Slim neutral four-stop thinking slider (Instant, Low, High, Max).
 * Uses a native range input for full keyboard, screen-reader, and touch-drag support,
 * paired with custom neutral visuals and clickable stop labels aligned directly under each stop.
 */
export function ThinkingEffortSlider({
  mode,
  onChange,
}: {
  mode: ResponseMode
  onChange: (mode: ResponseMode) => void
}) {
  const index = Math.max(0, MODES.findIndex((option) => option.value === mode))
  const label = MODES[index].label
  const pct = (index / (MODES.length - 1)) * 100

  return (
    <div className="px-1.5 py-1.5">
      <div className="relative flex h-7 items-center">
        <div className="pointer-events-none relative mx-[12.5%] h-0.5 flex-1 rounded-full bg-border-strong/55">
          <div
            className="absolute inset-y-0 left-0 rounded-full bg-foreground transition-[width] duration-150 ease-out motion-reduce:transition-none"
            style={{ width: `${pct}%` }}
          />
          {MODES.map((option, i) => (
            <span
              key={option.value}
              aria-hidden
              className={cn(
                'absolute top-1/2 size-1.5 -translate-x-1/2 -translate-y-1/2 rounded-full transition-colors duration-150',
                i <= index ? 'bg-foreground' : 'bg-border-strong',
              )}
              style={{ left: `${(i / (MODES.length - 1)) * 100}%` }}
            />
          ))}
        </div>
        <input
          type="range"
          min={0}
          max={MODES.length - 1}
          step={1}
          value={index}
          onChange={(event) => onChange(MODES[event.currentTarget.valueAsNumber].value)}
          aria-label="Thinking effort"
          aria-valuetext={label}
          className="peer absolute inset-0 h-full w-full cursor-pointer appearance-none bg-transparent opacity-0"
        />
        <span
          aria-hidden
          className={cn(
            'pointer-events-none absolute top-1/2 size-3.5 -translate-x-1/2 -translate-y-1/2 rounded-full bg-foreground ring-2 ring-popover transition-[left,transform] duration-150 ease-out motion-reduce:transition-none',
            'peer-hover:scale-110 peer-active:scale-110 peer-focus-visible:ring-2 peer-focus-visible:ring-ring peer-focus-visible:ring-offset-2 peer-focus-visible:ring-offset-popover',
          )}
          style={{ left: `calc(12.5% + ${pct * 0.75}%)` }}
        />
      </div>
      <div className="grid grid-cols-4">
        {MODES.map((option, i) => {
          const active = i === index
          return (
            <button
              key={option.value}
              type="button"
              tabIndex={-1}
              onClick={() => onChange(option.value)}
              className={cn(
                'rounded-inset py-1 text-center text-xs leading-4',
                HOVER_TRANSITION,
                active ? 'font-medium text-foreground' : 'text-muted-foreground hover:text-foreground',
              )}
            >
              {option.label}
            </button>
          )
        })}
      </div>
    </div>
  )
}

/**
 * Compact composer model and thinking effort picker. Selections apply to the next queued run
 * without rewriting saved provider credentials or settings.
 */
export function ComposerModelPicker({
  model,
  mode,
  onModelChange,
  onModeChange,
}: {
  model: ComposerModelSelection
  mode: ResponseMode
  onModelChange: (modelId: string) => void
  onModeChange: (mode: ResponseMode) => void
}) {
  const [open, setOpen] = useState(false)
  const hasChoices = model.choices.length > 1
  const index = Math.max(0, MODES.findIndex((option) => option.value === mode))
  const effortLabel = MODES[index].label
  const showEffortOnTrigger = model.supportsThinking && index > 0
  const ariaLabel = model.supportsThinking ? `Model: ${model.label}, thinking ${effortLabel}` : `Model: ${model.label}`
  const title = model.supportsThinking ? `${model.label} · ${effortLabel}` : model.label

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <Button
          variant="ghost"
          aria-label={ariaLabel}
          title={title}
          className="max-w-full min-w-0 shrink gap-1 rounded-full pr-2 pl-3 font-normal sm:max-w-60"
        >
          <span className="min-w-0 truncate">{model.label}</span>
          {showEffortOnTrigger && <span className="shrink-0 text-muted-foreground">· {effortLabel}</span>}
          <ChevronDown className="size-3.5 shrink-0 text-muted-foreground" aria-hidden />
        </Button>
      </PopoverTrigger>
      <PopoverContent
        align="end"
        side="top"
        aria-label={hasChoices ? 'Model and thinking effort' : 'Thinking effort'}
        className="w-60 gap-0 p-1"
        onEscapeKeyDown={(event) => {
          if (requestHoldIfPossible()) event.preventDefault()
        }}
        onCloseAutoFocus={(event) => {
          if (useLayoutStore.getState().settingsOpen) event.preventDefault()
        }}
      >
        {hasChoices && (
          <div role="radiogroup" aria-label="Model" className="flex flex-col">
            {model.choices.map((choice, i) => {
              const selected = choice.id === model.id
              return (
                <button
                  key={choice.id}
                  type="button"
                  role="radio"
                  aria-checked={selected}
                  tabIndex={selected ? 0 : -1}
                  title={choice.label}
                  onClick={() => {
                    onModelChange(choice.id)
                    if (!choice.supportsThinking) setOpen(false)
                  }}
                  onKeyDown={(event) => {
                    if (event.key !== 'ArrowDown' && event.key !== 'ArrowUp') return
                    event.preventDefault()
                    const next = (i + (event.key === 'ArrowDown' ? 1 : -1) + model.choices.length) % model.choices.length
                    onModelChange(model.choices[next].id)
                    const radios = event.currentTarget.parentElement?.querySelectorAll<HTMLButtonElement>('[role="radio"]')
                    radios?.[next]?.focus()
                  }}
                  className={cn(
                    MENU_ITEM,
                    'w-full justify-between text-left outline-hidden hover:bg-accent focus-visible:bg-accent',
                    HOVER_TRANSITION,
                  )}
                >
                  <span className="min-w-0 flex-1 truncate">{choice.label}</span>
                  {selected && <Check className="size-4 shrink-0 text-foreground" aria-hidden />}
                </button>
              )
            })}
          </div>
        )}

        {hasChoices && model.supportsThinking && <div role="separator" className="-mx-1 my-1 h-px bg-border" />}

        {model.supportsThinking && <ThinkingEffortSlider mode={mode} onChange={onModeChange} />}

        <div role="separator" className="-mx-1 my-1 h-px bg-border" />

        <button
          type="button"
          onClick={() => {
            setOpen(false)
            openModelSettings()
          }}
          className={cn(
            MENU_ITEM,
            'w-full text-left text-text-secondary outline-hidden hover:bg-accent hover:text-foreground focus-visible:bg-accent focus-visible:text-foreground',
            HOVER_TRANSITION,
          )}
        >
          <Settings className="size-4 shrink-0 text-muted-foreground" aria-hidden />
          <span>Model settings</span>
        </button>
      </PopoverContent>
    </Popover>
  )
}

/**
 * The model control in the message box. Providers with multiple models or Thinking support get
 * the compact picker in both start and steer boxes, since follow-ups start the next run too.
 */
export function ComposerModelControl({ mode }: { mode: 'start' | 'steer' }) {
  const resolved = useResolvedComposerModel()
  const responseMode = useLayoutStore((state) => state.responseMode)
  const setResponseMode = useLayoutStore((state) => state.setResponseMode)
  const setSelectedModel = useLayoutStore((state) => state.setSelectedModel)

  if (resolved && (resolved.choices.length > 1 || resolved.supportsThinking)) {
    return (
      <ComposerModelPicker
        model={resolved}
        mode={responseMode}
        onModelChange={setSelectedModel}
        onModeChange={setResponseMode}
      />
    )
  }
  if (resolved) {
    return <ModelSettingsButton sessionConnected modelId={resolved.id} />
  }
  return mode === 'start' ? <ModelSettingsButton /> : <ModelLabel />
}
