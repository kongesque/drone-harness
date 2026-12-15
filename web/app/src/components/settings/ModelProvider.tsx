import { useEffect, useId, useRef, useState, type ReactNode } from 'react'
import { ChevronDown, LoaderCircle } from 'lucide-react'
import { Button } from '@/components/ui/button'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import { FOCUS_RING } from '@/components/ui/surface'
import { requestHoldIfPossible } from '@/hooks/useEscapeHold'
import { modelName } from '@/lib/models'
import { cn } from '@/lib/utils'
import {
  configuredModel,
  describeDraft,
  draftFrom,
  loadProvider,
  saveProvider,
  testProvider,
  validateDraft,
  type ProviderConfig,
  type ProviderDraft,
  type ProviderField,
} from '@/sources/provider'
import { useLayoutStore } from '@/store/layout'
import { useLiveStore } from '@/store/live'
import { useMissionStore } from '@/store/mission'

const INPUT = cn(
  'h-8 w-full min-w-0 rounded-row border-[0.5px] border-border-strong bg-background px-3 text-sm text-foreground',
  'placeholder:text-muted-foreground disabled:opacity-60 aria-[invalid=true]:border-warn sm:max-w-72',
  FOCUS_RING,
)

export interface ProviderNotice {
  ok: boolean
  text: string
}

export interface ModelProviderViewProps {
  config: ProviderConfig
  draft: ProviderDraft
  pending?: 'test' | 'save'
  notice?: ProviderNotice
  fieldError?: ProviderField
  onSelectProvider: (providerId: string) => void
  onEdit: (fields: Partial<ProviderDraft>) => void
  onSubmit: (action: 'test' | 'save') => void
  inputRefs?: {
    model?: React.RefObject<HTMLInputElement | null>
    apiKey?: React.RefObject<HTMLInputElement | null>
    baseUrl?: React.RefObject<HTMLInputElement | null>
  }
}

/** One settings row: the label beside its control, or above it on a phone. */
function Field({ label, htmlFor, hint, children }: {
  label: string
  htmlFor?: string
  hint?: ReactNode
  children: ReactNode
}) {
  return (
    <div className="space-y-1.5 px-4 py-2.5">
      <div className="flex min-h-8 flex-col gap-1.5 sm:flex-row sm:items-center sm:justify-between sm:gap-6">
        {htmlFor ? (
          <label htmlFor={htmlFor} className="shrink-0">
            {label}
          </label>
        ) : (
          <span className="shrink-0">{label}</span>
        )}
        {children}
      </div>
      {hint}
    </div>
  )
}

function ProviderPicker({ config, value, onChange }: {
  config: ProviderConfig
  value: string
  onChange: (id: string) => void
}) {
  const label = config.providers.find((option) => option.id === value)?.label ?? value
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button variant="secondary" aria-label={`Provider: ${label}`} className="max-w-full self-start pr-2.5 font-normal sm:self-auto">
          <span className="truncate">{label}</span>
          <ChevronDown className="text-muted-foreground" aria-hidden />
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent
        align="end"
        className="w-52"
        onEscapeKeyDown={(event) => {
          if (requestHoldIfPossible()) event.preventDefault()
        }}
      >
        <DropdownMenuRadioGroup value={value} onValueChange={onChange}>
          {config.providers.map((option) => (
            <DropdownMenuRadioItem key={option.id} value={option.id}>
              {option.label}
            </DropdownMenuRadioItem>
          ))}
        </DropdownMenuRadioGroup>
      </DropdownMenuContent>
    </DropdownMenu>
  )
}

/**
 * Settings → Models: provider, model, key, and an optional endpoint, then Test and Save. One line
 * under the buttons says what happened. The response mode is chosen per request in the composer.
 */
export function ModelProviderView({
  config,
  draft,
  pending,
  notice,
  fieldError,
  onSelectProvider,
  onEdit,
  onSubmit,
  inputRefs,
}: ModelProviderViewProps) {
  const baseId = useId()
  const modelId = `${baseId}-model`
  const apiKeyId = `${baseId}-api-key`
  const apiKeyHintId = `${baseId}-api-key-hint`
  const baseUrlId = `${baseId}-base-url`
  const statusId = `${baseId}-status`

  const { isConfigured, draftProvider, activeBaseUrl, savedKey, savedKeyBlockedByEndpoint, isLoopbackCompatible, isDirty, canSave } =
    describeDraft(config, draft)
  const modelChoices = draftProvider?.modelChoices ?? []
  const busy = pending !== undefined
  const describedBy = (field: ProviderField, ...ids: (string | false)[]) =>
    [...ids, fieldError === field && statusId].filter(Boolean).join(' ') || undefined

  // One line of state: the latest result first, then anything the saved connection needs.
  const status: { text: string; tone: 'ok' | 'warn' | 'muted' } | null = notice
    ? { text: notice.text, tone: notice.ok ? 'ok' : 'warn' }
    : config.warning
      ? { text: config.warning, tone: 'warn' }
      : !isConfigured
        ? { text: 'Not connected. Natural-language missions need a model.', tone: 'muted' }
        : isDirty
          ? { text: 'Unsaved changes', tone: 'muted' }
          : config.storage === 'environment'
            ? { text: 'Using the server environment. Save to keep it in the app.', tone: 'muted' }
            : null

  return (
    <form
      noValidate
      autoComplete="off"
      aria-busy={busy}
      className="space-y-4"
      onSubmit={(event) => {
        event.preventDefault()
        onSubmit('save')
      }}
    >
      <fieldset disabled={busy} className="min-w-0 divide-y-[0.5px] divide-border overflow-hidden rounded-dialog bg-card">
        <Field label="Provider">
          <ProviderPicker config={config} value={draft.provider} onChange={onSelectProvider} />
        </Field>

        <Field label="Model" htmlFor={modelId}>
          <div className="flex w-full min-w-0 items-center gap-1 sm:max-w-72">
            <input
              ref={inputRefs?.model}
              id={modelId}
              type="text"
              value={draft.model}
              placeholder={draftProvider?.model || 'Model ID'}
              onChange={(event) => onEdit({ model: event.target.value })}
              spellCheck={false}
              maxLength={160}
              aria-required={!draftProvider?.model || undefined}
              aria-invalid={fieldError === 'model' || undefined}
              aria-describedby={describedBy('model')}
              className={INPUT}
            />
            {modelChoices.length > 0 && (
              <DropdownMenu>
                <DropdownMenuTrigger asChild>
                  <Button variant="ghost" size="icon" className="size-8" aria-label="Choose a model" title="Choose a model">
                    <ChevronDown aria-hidden />
                  </Button>
                </DropdownMenuTrigger>
                <DropdownMenuContent
                  align="end"
                  className="w-52"
                  onEscapeKeyDown={(event) => {
                    if (requestHoldIfPossible()) event.preventDefault()
                  }}
                >
                  <DropdownMenuRadioGroup
                    value={draft.model.trim() || draftProvider?.model}
                    onValueChange={(model) => onEdit({ model })}
                  >
                    {modelChoices.map((option) => (
                      <DropdownMenuRadioItem key={option.id} value={option.id}>
                        {option.label}
                      </DropdownMenuRadioItem>
                    ))}
                  </DropdownMenuRadioGroup>
                </DropdownMenuContent>
              </DropdownMenu>
            )}
          </div>
        </Field>

        <Field
          label="API key"
          htmlFor={apiKeyId}
          hint={
            savedKeyBlockedByEndpoint && !draft.apiKey ? (
              <p id={apiKeyHintId} className="text-xs text-warn">
                The saved key is only sent to {activeBaseUrl}.
              </p>
            ) : null
          }
        >
          <input
            ref={inputRefs?.apiKey}
            id={apiKeyId}
            type="password"
            value={draft.apiKey}
            placeholder={savedKey ? 'Saved key' : isLoopbackCompatible ? 'Optional on localhost' : 'Required'}
            onChange={(event) => onEdit({ apiKey: event.target.value })}
            autoComplete="new-password"
            spellCheck={false}
            maxLength={2048}
            aria-invalid={fieldError === 'apiKey' || undefined}
            aria-describedby={describedBy('apiKey', savedKeyBlockedByEndpoint && !draft.apiKey && apiKeyHintId)}
            className={INPUT}
          />
        </Field>

        <Field label="Endpoint" htmlFor={baseUrlId}>
          <input
            ref={inputRefs?.baseUrl}
            id={baseUrlId}
            type="url"
            inputMode="url"
            value={draft.baseUrl}
            placeholder={draftProvider?.baseUrl || 'http://127.0.0.1:11434/v1'}
            onChange={(event) => onEdit({ baseUrl: event.target.value })}
            spellCheck={false}
            maxLength={1024}
            aria-required={!draftProvider?.baseUrl || undefined}
            aria-invalid={fieldError === 'baseUrl' || undefined}
            aria-describedby={describedBy('baseUrl')}
            className={INPUT}
          />
        </Field>
      </fieldset>

      <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
        <div className="flex gap-2">
          <Button variant="secondary" disabled={busy} onClick={() => onSubmit('test')}>
            {pending === 'test' && <LoaderCircle className="motion-safe:animate-spin" aria-hidden />}
            Test connection
          </Button>
          <Button type="submit" disabled={busy || !canSave}>
            {pending === 'save' && <LoaderCircle className="motion-safe:animate-spin" aria-hidden />}
            Save
          </Button>
        </div>
        <p
          id={statusId}
          role={status?.tone === 'warn' ? 'alert' : 'status'}
          aria-live={status?.tone === 'warn' ? undefined : 'polite'}
          className={cn(
            'min-w-0 flex-1 basis-56 text-xs break-words',
            status?.tone === 'warn' ? 'text-warn' : 'text-muted-foreground',
          )}
        >
          {pending === 'test' ? 'Testing…' : pending === 'save' ? 'Saving…' : status?.text}
        </p>
      </div>
    </form>
  )
}

type ProviderEdits = Pick<ProviderDraft, 'model' | 'baseUrl'>

export function ModelProvider() {
  const [config, setConfig] = useState<ProviderConfig>()
  const [draft, setDraft] = useState<ProviderDraft>()
  // Remember model settings per provider while switching. API keys are never retained.
  const [draftsByProvider, setDraftsByProvider] = useState<Record<string, ProviderEdits>>({})
  const [loadError, setLoadError] = useState<string>()
  const [attempt, setAttempt] = useState(0)
  const [pending, setPending] = useState<'test' | 'save'>()
  const [notice, setNotice] = useState<ProviderNotice>()
  const [fieldError, setFieldError] = useState<ProviderField>()

  const modelRef = useRef<HTMLInputElement>(null)
  const apiKeyRef = useRef<HTMLInputElement>(null)
  const baseUrlRef = useRef<HTMLInputElement>(null)

  const runInProgress = useMissionStore((state) => {
    const latestId = state.mission.runOrder.at(-1)
    const latest = latestId ? state.mission.runs[latestId] : undefined
    return latest !== undefined && latest.phase !== 'finished'
  })

  useEffect(() => {
    const controller = new AbortController()
    void loadProvider(controller.signal)
      .then((settings) => {
        if (controller.signal.aborted) return
        setConfig(settings)
        setDraft(draftFrom(settings))
        setDraftsByProvider({})
      })
      .catch((error: Error) => {
        if (!controller.signal.aborted) setLoadError(error.message)
      })
    return () => controller.abort()
  }, [attempt])

  if (loadError) {
    return (
      <div className="flex flex-wrap items-center gap-3">
        <p role="alert" className="min-w-0 flex-1 basis-56 text-sm text-warn">
          {loadError}
        </p>
        <Button
          variant="secondary"
          onClick={() => {
            setLoadError(undefined)
            setAttempt((current) => current + 1)
          }}
        >
          Try again
        </Button>
      </div>
    )
  }

  if (!config || !draft) {
    return (
      <div role="status" className="appear-late">
        <div className="h-48 rounded-dialog bg-card motion-safe:animate-pulse" />
        <span className="sr-only">Loading model settings…</span>
      </div>
    )
  }

  const focusField = (field: ProviderField) => {
    if (field === 'model') modelRef.current?.focus()
    else if (field === 'apiKey') apiKeyRef.current?.focus()
    else if (field === 'baseUrl') baseUrlRef.current?.focus()
  }

  const edit = (fields: Partial<ProviderDraft>) => {
    const next = { ...draft, ...fields }
    setDraft(next)
    setDraftsByProvider((previous) => ({ ...previous, [next.provider]: { model: next.model, baseUrl: next.baseUrl } }))
    setNotice(undefined)
    setFieldError(undefined)
  }

  const selectProvider = (id: string) => {
    if (id === draft.provider) return
    const remembered = draftsByProvider[id]
    const choice = config.providers.find((option) => option.id === id)
    const fallback =
      id === config.provider
        ? { model: config.model, baseUrl: config.baseUrl }
        : { model: choice?.model ?? '', baseUrl: '' }
    setDraftsByProvider((previous) => ({
      ...previous,
      [draft.provider]: { model: draft.model, baseUrl: draft.baseUrl },
    }))
    setDraft({ ...(remembered ?? fallback), provider: id, apiKey: '' })
    setNotice(undefined)
    setFieldError(undefined)
  }

  const submit = async (action: 'test' | 'save') => {
    if (pending) return
    const issue = validateDraft(config, draft)
    if (issue) {
      setFieldError(issue.field)
      setNotice({ ok: false, text: issue.message })
      if (issue.field !== 'provider') focusField(issue.field)
      return
    }

    const unsaved = describeDraft(config, draft).canSave
    setPending(action)
    setNotice(undefined)
    setFieldError(undefined)
    try {
      if (action === 'test') {
        const { latencyMs } = await testProvider(draft)
        setNotice({ ok: true, text: `Replied in ${latencyMs} ms.${unsaved ? ' Save to use it.' : ''}` })
      } else {
        const saved = await saveProvider(draft)
        useLiveStore.setState({ archivedNextModel: configuredModel(saved) })
        useLayoutStore.getState().setSelectedModel(null)
        setConfig(saved)
        setDraft(draftFrom(saved))
        setDraftsByProvider({})
        const savedModel = modelName(saved.model)
        setNotice({
          ok: true,
          text: runInProgress
            ? `Saved. The current run keeps its model; the next uses ${savedModel}.`
            : `Saved. New missions use ${savedModel}.`,
        })
      }
    } catch (error) {
      setNotice({ ok: false, text: error instanceof Error ? error.message : 'Could not complete the request.' })
    } finally {
      setPending(undefined)
    }
  }

  return (
    <ModelProviderView
      config={config}
      draft={draft}
      pending={pending}
      notice={notice}
      fieldError={fieldError}
      onSelectProvider={selectProvider}
      onEdit={edit}
      onSubmit={(action) => void submit(action)}
      inputRefs={{ model: modelRef, apiKey: apiKeyRef, baseUrl: baseUrlRef }}
    />
  )
}
