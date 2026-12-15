import { useEffect, useId, useRef, useState } from 'react'
import { CircleCheck, LoaderCircle, RotateCcw, TriangleAlert } from 'lucide-react'
import { RadioGroup } from 'radix-ui'
import { DoneTick } from '@/components/run/StatusIcon'
import { Button } from '@/components/ui/button'
import { FOCUS_RING, HOVER_TRANSITION } from '@/components/ui/surface'
import { modelName } from '@/lib/models'
import { cn } from '@/lib/utils'
import {
  describeDraft,
  draftFrom,
  loadProvider,
  saveProvider,
  supportsThinking,
  testProvider,
  validateDraft,
  type ProviderConfig,
  type ProviderDraft,
  type ProviderField,
  type ProviderStorage,
} from '@/sources/provider'
import { useMissionStore } from '@/store/mission'
import { PlannerMode } from './PlannerMode'

const INPUT = cn(
  'h-9 w-full rounded-row border-[0.5px] border-border-strong bg-background px-3 text-sm text-foreground',
  'placeholder:text-muted-foreground disabled:opacity-60 aria-[invalid=true]:border-warn',
  FOCUS_RING,
)

const INLINE_ACTION = cn(
  'rounded-inset px-1.5 py-0.5 text-xs text-text-secondary hover:bg-accent hover:text-foreground disabled:pointer-events-none disabled:opacity-50',
  HOVER_TRANSITION,
  FOCUS_RING,
)

const PROVIDER_SUMMARY: Record<string, string> = {
  deepseek: 'Official DeepSeek chat completions API.',
  openai: 'Official OpenAI chat completions API.',
  compatible: 'OpenAI-compatible /v1 server such as Ollama, vLLM, LM Studio, or a gateway.',
}

const STORAGE_ACTIVE_DETAIL: Record<ProviderStorage, { withKey: string; withoutKey: string }> = {
  keychain: {
    withKey: 'API key saved in system keychain',
    withoutKey: 'Saved in system keychain · no API key',
  },
  'private-file': {
    withKey: 'API key saved in a private local file',
    withoutKey: 'Saved in a private local file · no API key',
  },
  environment: {
    withKey: 'Loaded from server environment — save below to store in the app',
    withoutKey: 'Loaded from server environment',
  },
}

const STORAGE_REUSE_NOTE: Record<ProviderStorage, string> = {
  keychain: 'Stored in the system keychain on this computer.',
  'private-file': 'Stored in a private owner-only file on this computer.',
  environment: 'Using the server environment key. Save to store it in the app.',
}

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
  runInProgress?: boolean
  onSelectProvider: (providerId: string) => void
  onEdit: (fields: Partial<ProviderDraft>) => void
  onReset: () => void
  onSubmit: (action: 'test' | 'save') => void
  inputRefs?: {
    model?: React.RefObject<HTMLInputElement | null>
    apiKey?: React.RefObject<HTMLInputElement | null>
    baseUrl?: React.RefObject<HTMLInputElement | null>
  }
}

export function ModelProviderView({
  config,
  draft,
  pending,
  notice,
  fieldError,
  runInProgress = false,
  onSelectProvider,
  onEdit,
  onReset,
  onSubmit,
  inputRefs,
}: ModelProviderViewProps) {
  const baseId = useId()
  const activeHeadingId = `${baseId}-active`
  const settingsHeadingId = `${baseId}-settings`
  const providerLabelId = `${baseId}-provider`
  const modelId = `${baseId}-model`
  const modelHintId = `${baseId}-model-hint`
  const apiKeyId = `${baseId}-api-key`
  const apiKeyHintId = `${baseId}-api-key-hint`
  const baseUrlId = `${baseId}-base-url`
  const baseUrlHintId = `${baseId}-base-url-hint`

  const summary = describeDraft(config, draft)
  const {
    isConfigured,
    activeProvider,
    draftProvider,
    activeBaseUrl,
    endpoint,
    effectiveModel,
    savedKey,
    savedKeyBlockedByEndpoint,
    isLoopbackCompatible,
    isDirty,
    hasEditsFromInitial,
    canSave,
  } = summary

  const activeDisplayModel = modelName(config.model)
  const activeStorageText = config.storage
    ? config.hasApiKey
      ? STORAGE_ACTIVE_DETAIL[config.storage].withKey
      : STORAGE_ACTIVE_DETAIL[config.storage].withoutKey
    : ''
  const activeMetaParts = [
    supportsThinking(activeProvider, config.model) ? (config.thinking ? 'Thinking' : 'Instant') : null,
    activeBaseUrl,
    activeDisplayModel !== config.model ? `Model ID ${config.model}` : null,
    activeStorageText,
  ].filter(Boolean)

  const trimmedModel = draft.model.trim()
  const modelHasSpaces = /\s/.test(trimmedModel)
  const trimmedKey = draft.apiKey.trim()
  const keyHasWhitespace = (draft.apiKey !== '' && trimmedKey === '') || /\s/.test(trimmedKey)
  const hasCustomDefaultModel = Boolean(draftProvider?.model && trimmedModel && trimmedModel !== draftProvider.model)
  const hasCustomDefaultEndpoint = Boolean(draftProvider?.baseUrl && draft.baseUrl.trim() !== '')

  const providerDescription =
    PROVIDER_SUMMARY[draft.provider] ??
    (draftProvider?.baseUrl ? `Default endpoint ${draftProvider.baseUrl}.` : 'Custom OpenAI-compatible endpoint.')

  const pendingText =
    pending === 'test'
      ? `Testing connection with ${draftProvider?.label ?? draft.provider}${effectiveModel ? ` (${modelName(effectiveModel)})` : ''}…`
      : pending === 'save'
        ? 'Saving connection settings…'
        : null

  return (
    <div className="space-y-6">
      <section aria-labelledby={activeHeadingId} className="space-y-2">
        <div className="flex items-center justify-between gap-3 px-1">
          <h3 id={activeHeadingId} className="text-xs text-muted-foreground">
            Active connection
          </h3>
          {runInProgress && isConfigured && (
            <span className="text-xs text-muted-foreground">In-progress run keeps its starting model and mode</span>
          )}
        </div>

        <div className="rounded-dialog bg-card px-4 py-3">
          {isConfigured ? (
            <>
              <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
                <span className="size-2 shrink-0 rounded-full bg-ok" aria-hidden />
                <span className="font-medium">{activeProvider?.label ?? config.provider}</span>
                <span className="text-muted-foreground" aria-hidden>
                  ·
                </span>
                <span className="min-w-0 truncate text-text-secondary">{activeDisplayModel}</span>
              </div>
              {activeMetaParts.length > 0 && (
                <p className="mt-1 pl-4 text-xs leading-5 text-muted-foreground">{activeMetaParts.join(' · ')}</p>
              )}
            </>
          ) : (
            <>
              <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
                <span
                  className={cn('size-2 shrink-0 rounded-full', config.warning ? 'bg-warn' : 'bg-neutral-500')}
                  aria-hidden
                />
                <span className="font-medium">No model connected</span>
                <span className="text-muted-foreground" aria-hidden>
                  ·
                </span>
                <span className="text-text-secondary">/dsl plans only</span>
              </div>
              <p className="mt-1 pl-4 text-xs leading-5 text-muted-foreground">
                Choose a provider below, test the connection, and save to enable natural-language missions.
              </p>
            </>
          )}
        </div>

        {config.warning && (
          <p role="status" className="flex items-start gap-2 px-1 text-xs leading-5 text-warn">
            <TriangleAlert className="mt-0.5 size-3.5 shrink-0" aria-hidden />
            <span>{config.warning}</span>
          </p>
        )}
      </section>

      <form
        noValidate
        autoComplete="off"
        aria-labelledby={settingsHeadingId}
        aria-busy={pending !== undefined}
        className="space-y-4"
        onSubmit={(event) => {
          event.preventDefault()
          onSubmit('save')
        }}
      >
        <div className="space-y-2">
          <div className="flex min-h-6 flex-wrap items-center justify-between gap-2 px-1">
            <h3 id={settingsHeadingId} className="text-xs text-muted-foreground">
              {isConfigured ? 'Connection settings' : 'Set up connection'}
            </h3>
            {(isDirty || hasEditsFromInitial) && (
              <div className="flex items-center gap-2">
                {isDirty && (
                  <span className="inline-flex items-center gap-1.5 text-xs text-text-secondary">
                    <span className="size-1.5 rounded-full bg-warn" aria-hidden />
                    Unsaved changes
                  </span>
                )}
                <button type="button" disabled={pending !== undefined} onClick={onReset} className={INLINE_ACTION}>
                  <span className="inline-flex items-center gap-1">
                    <RotateCcw className="size-3" aria-hidden />
                    Reset
                  </span>
                </button>
              </div>
            )}
          </div>

          <fieldset
            disabled={pending !== undefined}
            className="divide-y-[0.5px] divide-border overflow-hidden rounded-dialog bg-card"
          >
            {/* 1. Provider */}
            <div className="space-y-2 px-4 py-3.5">
              <div id={providerLabelId} className="text-sm">
                Provider
              </div>
              <RadioGroup.Root
                value={draft.provider}
                onValueChange={onSelectProvider}
                aria-labelledby={providerLabelId}
                className="flex flex-col gap-1 rounded-row border-[0.5px] border-border-strong bg-background p-1 sm:flex-row"
              >
                {config.providers.map((option) => {
                  const isActiveProvider = isConfigured && option.id === config.provider
                  return (
                    <RadioGroup.Item
                      key={option.id}
                      value={option.id}
                      className={cn(
                        'flex min-h-8 flex-auto items-center justify-center gap-2 rounded-inset px-3 py-1 text-sm text-text-secondary outline-none',
                        'hover:text-foreground data-[state=checked]:bg-foreground/[0.09] data-[state=checked]:font-medium data-[state=checked]:text-foreground',
                        'disabled:opacity-60',
                        HOVER_TRANSITION,
                        FOCUS_RING,
                      )}
                    >
                      {isActiveProvider && (
                        <>
                          <span className="size-1.5 shrink-0 rounded-full bg-ok" aria-hidden />
                          <span className="sr-only">Active: </span>
                        </>
                      )}
                      <span>{option.label}</span>
                    </RadioGroup.Item>
                  )
                })}
              </RadioGroup.Root>
              <p className="text-xs text-muted-foreground">{providerDescription}</p>
            </div>

            {/* 2. Model ID */}
            <div className="space-y-1.5 px-4 py-3.5">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <label htmlFor={modelId} className="text-sm">
                  Model ID
                </label>
                {draftProvider?.model ? (
                  hasCustomDefaultModel ? (
                    <button
                      type="button"
                      onClick={() => onEdit({ model: draftProvider.model })}
                      className={INLINE_ACTION}
                    >
                      Use default ({draftProvider.model})
                    </button>
                  ) : (
                    <span className="text-xs text-muted-foreground">Default: {draftProvider.model}</span>
                  )
                ) : (
                  <span className="text-xs text-muted-foreground">Required</span>
                )}
              </div>
              <input
                ref={inputRefs?.model}
                id={modelId}
                type="text"
                value={draft.model}
                placeholder={draftProvider?.model || 'e.g. qwen2.5:14b or llama-3.3-70b'}
                onChange={(event) => onEdit({ model: event.target.value })}
                spellCheck={false}
                maxLength={160}
                aria-invalid={fieldError === 'model' || modelHasSpaces || undefined}
                aria-describedby={modelHintId}
                className={INPUT}
              />
              <p
                id={modelHintId}
                className={cn('text-xs', modelHasSpaces ? 'text-warn' : 'text-muted-foreground')}
              >
                {modelHasSpaces
                  ? 'Model IDs cannot contain spaces.'
                  : effectiveModel === 'deepseek-flash'
                    ? `Displayed as ${modelName('deepseek-flash')} in the mission composer.`
                    : draftProvider?.model
                      ? 'Exact model identifier sent to the provider.'
                      : 'Enter the exact model identifier served by your endpoint.'}
              </p>
            </div>

            {supportsThinking(draftProvider, effectiveModel) && (
              <div className="px-4 py-3.5">
                <PlannerMode
                  thinking={draft.thinking ?? false}
                  disabled={pending !== undefined}
                  onChange={(thinking) => onEdit({ thinking })}
                />
              </div>
            )}

            {/* API key */}
            <div className="space-y-1.5 px-4 py-3.5">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <label htmlFor={apiKeyId} className="text-sm">
                  API key
                </label>
                {savedKey && !draft.apiKey ? (
                  <span className="inline-flex items-center gap-1.5 text-xs text-text-secondary">
                    <DoneTick className="size-3.5" />
                    Reusing saved key
                  </span>
                ) : savedKey && draft.apiKey ? (
                  <span className="inline-flex items-center gap-2 text-xs">
                    <span className="text-text-secondary">Replacing saved key</span>
                    <button type="button" onClick={() => onEdit({ apiKey: '' })} className={INLINE_ACTION}>
                      Keep saved key
                    </button>
                  </span>
                ) : draft.apiKey ? (
                  <button type="button" onClick={() => onEdit({ apiKey: '' })} className={INLINE_ACTION}>
                    Clear
                  </button>
                ) : isLoopbackCompatible ? (
                  <span className="text-xs text-muted-foreground">Optional on localhost</span>
                ) : savedKeyBlockedByEndpoint ? (
                  <span className="text-xs text-warn">New key required for custom URL</span>
                ) : (
                  <span className="text-xs text-muted-foreground">
                    {draftProvider?.baseUrl ? 'Required' : 'Required for remote URLs'}
                  </span>
                )}
              </div>
              <input
                ref={inputRefs?.apiKey}
                id={apiKeyId}
                type="password"
                value={draft.apiKey}
                placeholder={
                  savedKey
                    ? 'Leave blank to reuse saved key, or enter a new key'
                    : isLoopbackCompatible
                      ? 'Leave blank if your local server needs no key'
                      : 'Enter API key'
                }
                onChange={(event) => onEdit({ apiKey: event.target.value })}
                autoComplete="new-password"
                spellCheck={false}
                maxLength={2048}
                aria-invalid={fieldError === 'apiKey' || keyHasWhitespace || undefined}
                aria-describedby={apiKeyHintId}
                className={INPUT}
              />
              <p
                id={apiKeyHintId}
                className={cn(
                  'text-xs',
                  keyHasWhitespace || savedKeyBlockedByEndpoint ? 'text-warn' : 'text-muted-foreground',
                )}
              >
                {keyHasWhitespace
                  ? 'API keys cannot contain spaces.'
                  : savedKeyBlockedByEndpoint
                    ? `For security, the saved key is only reused with ${activeBaseUrl}.`
                    : savedKey && !draft.apiKey && config.storage
                      ? STORAGE_REUSE_NOTE[config.storage]
                      : draft.provider === 'compatible' && !endpoint.effective
                        ? 'Required for remote HTTPS endpoints; optional for local loopback servers.'
                        : 'The flight server uses this key to authenticate with the selected endpoint.'}
              </p>
            </div>

            {/* Custom endpoint / Base URL */}
            <div className="space-y-1.5 px-4 py-3.5">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <label htmlFor={baseUrlId} className="text-sm">
                  {draftProvider?.baseUrl ? 'Custom endpoint' : 'Base URL'}
                </label>
                {draftProvider?.baseUrl ? (
                  hasCustomDefaultEndpoint ? (
                    <button type="button" onClick={() => onEdit({ baseUrl: '' })} className={INLINE_ACTION}>
                      Use default
                    </button>
                  ) : (
                    <span className="text-xs text-muted-foreground">Optional</span>
                  )
                ) : (
                  <span className="text-xs text-muted-foreground">Required</span>
                )}
              </div>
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
                aria-invalid={fieldError === 'baseUrl' || Boolean(endpoint.issue) || undefined}
                aria-describedby={baseUrlHintId}
                className={INPUT}
              />
              <p
                id={baseUrlHintId}
                className={cn('text-xs', endpoint.issue ? 'text-warn' : 'text-muted-foreground')}
              >
                {endpoint.issue
                  ? endpoint.issue
                  : draftProvider?.baseUrl
                    ? endpoint.usingDefault
                      ? `Defaults to ${draftProvider.baseUrl}. Override only for a proxy or gateway.`
                      : `Overriding default (${draftProvider.baseUrl}). Remote hosts require HTTPS.`
                    : isLoopbackCompatible
                      ? 'Local loopback endpoint — HTTP is allowed and an API key is optional.'
                      : 'OpenAI-compatible /v1 URL. Use HTTPS for remote hosts, or HTTP on localhost / 127.0.0.1.'}
              </p>
            </div>
          </fieldset>
        </div>

        {pendingText ? (
          <div role="status" aria-live="polite" className="flex items-start gap-2.5 rounded-row bg-card px-3.5 py-2.5 text-sm text-text-secondary">
            <LoaderCircle className="mt-0.5 size-4 shrink-0 motion-safe:animate-spin" aria-hidden />
            <span>{pendingText}</span>
          </div>
        ) : (
          notice && (
            <div
              role={notice.ok ? 'status' : 'alert'}
              aria-live={notice.ok ? 'polite' : undefined}
              className={cn(
                'flex items-start gap-2.5 rounded-row bg-card px-3.5 py-2.5 text-sm',
                notice.ok ? 'text-text-secondary' : 'text-warn',
              )}
            >
              {notice.ok ? (
                <CircleCheck className="mt-0.5 size-4 shrink-0 text-ok" aria-hidden />
              ) : (
                <TriangleAlert className="mt-0.5 size-4 shrink-0 text-warn" aria-hidden />
              )}
              <span>{notice.text}</span>
            </div>
          )
        )}

        <div className="flex flex-wrap items-center gap-2">
          <Button variant="secondary" disabled={pending !== undefined} onClick={() => onSubmit('test')}>
            {pending === 'test' && <LoaderCircle className="motion-safe:animate-spin" aria-hidden />}
            {pending === 'test' ? 'Testing…' : 'Test connection'}
          </Button>
          <Button type="submit" disabled={pending !== undefined || !canSave}>
            {pending === 'save' && <LoaderCircle className="motion-safe:animate-spin" aria-hidden />}
            {pending === 'save' ? 'Saving…' : 'Save connection'}
          </Button>
          {isConfigured && !canSave && pending === undefined && (
            <span className="px-1 text-xs text-muted-foreground">All changes saved</span>
          )}
        </div>
      </form>
    </div>
  )
}

type ProviderEdits = Pick<ProviderDraft, 'model' | 'baseUrl' | 'thinking'>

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
      <div className="space-y-3 rounded-dialog bg-card p-4">
        <div role="alert" className="flex items-start gap-2.5 text-sm text-warn">
          <TriangleAlert className="mt-0.5 size-4 shrink-0" aria-hidden />
          <div className="space-y-1">
            <p className="font-medium text-foreground">Could not load model settings</p>
            <p>{loadError}</p>
          </div>
        </div>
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
      <div role="status" className="appear-late space-y-6">
        <div className="space-y-2">
          <div className="h-3.5 w-28 rounded-full bg-muted motion-safe:animate-pulse" />
          <div className="h-16 rounded-dialog bg-card motion-safe:animate-pulse" />
        </div>
        <div className="space-y-2">
          <div className="h-3.5 w-32 rounded-full bg-muted motion-safe:animate-pulse" />
          <div className="h-64 rounded-dialog bg-card motion-safe:animate-pulse" />
        </div>
        <span className="sr-only">Loading provider settings…</span>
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
    const choice = config.providers.find((option) => option.id === next.provider)
    if (!supportsThinking(choice, next.model)) next.thinking = false
    setDraft(next)
    setDraftsByProvider((previous) => ({
      ...previous,
      [next.provider]: { model: next.model, baseUrl: next.baseUrl, thinking: next.thinking },
    }))
    setNotice(undefined)
    setFieldError(undefined)
  }

  const selectProvider = (id: string) => {
    if (id === draft.provider) return
    const remembered = draftsByProvider[id]
    const choice = config.providers.find((option) => option.id === id)
    const fallback =
      id === config.provider
        ? { model: config.model, baseUrl: config.baseUrl, thinking: config.thinking ?? false }
        : { model: choice?.model ?? '', baseUrl: '', thinking: false }
    setDraftsByProvider((previous) => ({
      ...previous,
      [draft.provider]: { model: draft.model, baseUrl: draft.baseUrl, thinking: draft.thinking },
    }))
    setDraft({
      ...(remembered ?? fallback),
      provider: id,
      apiKey: '',
    })
    setNotice(undefined)
    setFieldError(undefined)
  }

  const reset = () => {
    setDraft(draftFrom(config))
    setDraftsByProvider({})
    setNotice(undefined)
    setFieldError(undefined)
  }

  const submit = async (action: 'test' | 'save') => {
    if (pending) return
    const issue = validateDraft(config, draft)
    if (issue) {
      setFieldError(issue.field)
      setNotice({ ok: false, text: issue.message })
      focusField(issue.field)
      return
    }

    const summaryBefore = describeDraft(config, draft)
    setPending(action)
    setNotice(undefined)
    setFieldError(undefined)
    try {
      if (action === 'test') {
        const { latencyMs } = await testProvider(draft)
        setNotice({
          ok: true,
          text: summaryBefore.canSave
            ? `Model replied in ${latencyMs} ms. Save connection to use it for missions.`
            : `Active model replied in ${latencyMs} ms.`,
        })
      } else {
        const saved = await saveProvider(draft)
        setConfig(saved)
        setDraft(draftFrom(saved))
        setDraftsByProvider({})
        const savedModel = modelName(saved.model)
        setNotice({
          ok: true,
          text: runInProgress
            ? `Connection saved. The active run keeps its model; new missions will use ${savedModel}.`
            : `Connection saved. New missions will use ${savedModel}.`,
        })
      }
    } catch (error) {
      setNotice({
        ok: false,
        text: error instanceof Error ? error.message : 'Could not complete the request.',
      })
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
      runInProgress={runInProgress}
      onSelectProvider={selectProvider}
      onEdit={edit}
      onReset={reset}
      onSubmit={(action) => void submit(action)}
      inputRefs={{ model: modelRef, apiKey: apiKeyRef, baseUrl: baseUrlRef }}
    />
  )
}
