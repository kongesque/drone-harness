import { useEffect, useState, type ComponentProps } from 'react'
import { ChevronDown, CircleCheck, LoaderCircle, TriangleAlert } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { FOCUS_RING } from '@/components/ui/surface'
import { cn } from '@/lib/utils'
import { loadProvider, saveProvider, testProvider, type ProviderConfig, type ProviderDraft } from '@/sources/provider'

const INPUT = cn(
  'h-9 w-full rounded-row border-[0.5px] border-border-strong bg-background px-3 text-sm text-foreground',
  'placeholder:text-muted-foreground disabled:opacity-60',
  FOCUS_RING,
)

const STORAGE_LABEL = {
  keychain: 'Saved in the system keychain.',
  'private-file': 'Saved in a private file on this computer.',
  environment: 'Using the existing environment configuration. Save to keep it in the app.',
}

function Field({ label, ...input }: ComponentProps<'input'> & { label: string }) {
  return (
    <label className="flex min-w-0 flex-col gap-1.5 text-sm">
      <span>{label}</span>
      <input {...input} className={INPUT} />
    </label>
  )
}

function draftFrom(config: ProviderConfig): ProviderDraft {
  return { provider: config.provider, model: config.model, baseUrl: config.baseUrl, apiKey: '' }
}

export function ModelProvider() {
  const [config, setConfig] = useState<ProviderConfig>()
  const [draft, setDraft] = useState<ProviderDraft>()
  const [loadError, setLoadError] = useState<string>()
  const [attempt, setAttempt] = useState(0)
  const [pending, setPending] = useState<'test' | 'save'>()
  const [notice, setNotice] = useState<{ ok: boolean; text: string }>()

  useEffect(() => {
    const controller = new AbortController()
    void loadProvider(controller.signal)
      .then((settings) => {
        if (controller.signal.aborted) return
        setConfig(settings)
        setDraft(draftFrom(settings))
      })
      .catch((error: Error) => {
        if (!controller.signal.aborted) setLoadError(error.message)
      })
    return () => controller.abort()
  }, [attempt])

  if (loadError) {
    return (
      <div className="space-y-3">
        <p role="alert" className="text-sm text-warn">{loadError}</p>
        <Button variant="secondary" onClick={() => { setLoadError(undefined); setAttempt(attempt + 1) }}>
          Try again
        </Button>
      </div>
    )
  }
  if (!config || !draft) return <p role="status" className="text-sm text-muted-foreground">Loading provider settings…</p>

  const provider = config.providers.find((option) => option.id === draft.provider)
  const savedKey = config.hasApiKey && draft.provider === config.provider
    && (draft.baseUrl.trim().replace(/\/+$/, '') || provider?.baseUrl) === (config.baseUrl || provider?.baseUrl)

  const edit = (fields: Partial<ProviderDraft>) => {
    setDraft({ ...draft, ...fields })
    setNotice(undefined)
  }

  const submit = async (action: 'test' | 'save') => {
    if (pending) return
    setPending(action)
    setNotice(undefined)
    try {
      if (action === 'test') {
        const { latencyMs } = await testProvider(draft)
        setNotice({ ok: true, text: `Model replied in ${latencyMs} ms.` })
      } else {
        const saved = await saveProvider(draft)
        setConfig(saved)
        setDraft(draftFrom(saved))
        setNotice({ ok: true, text: 'Connection saved. The next mission will use this model.' })
      }
    } catch (error) {
      setNotice({ ok: false, text: error instanceof Error ? error.message : 'Could not complete the request.' })
    } finally {
      setPending(undefined)
    }
  }

  return (
    <form autoComplete="off" className="space-y-4" onSubmit={(event) => { event.preventDefault(); void submit('save') }}>
      <fieldset disabled={pending !== undefined} className="space-y-4 rounded-dialog bg-card p-4">
        <div className="grid gap-4 lg:grid-cols-2">
          <label className="flex min-w-0 flex-col gap-1.5 text-sm">
            <span>Provider</span>
            <span className="relative">
              <select
                className={cn(INPUT, 'appearance-none pr-8')}
                value={draft.provider}
                onChange={(event) => {
                  const id = event.target.value
                  const choice = config.providers.find((option) => option.id === id)
                  edit(id === config.provider ? draftFrom(config) : {
                    provider: id, model: choice?.model ?? '', baseUrl: '', apiKey: '',
                  })
                }}
              >
                {config.providers.map((option) => <option key={option.id} value={option.id}>{option.label}</option>)}
              </select>
              <ChevronDown className="pointer-events-none absolute top-2.5 right-3 size-4 text-muted-foreground" aria-hidden />
            </span>
          </label>
          <Field
            label="Model ID"
            placeholder={provider?.model || 'Model name from your provider'}
            value={draft.model}
            onChange={(event) => edit({ model: event.target.value })}
            spellCheck={false}
            maxLength={160}
          />
        </div>
        <Field
          label="API key"
          type="password"
          placeholder={savedKey ? 'Saved key · leave blank to reuse' : 'Enter an API key'}
          value={draft.apiKey}
          onChange={(event) => edit({ apiKey: event.target.value })}
          autoComplete="new-password"
          maxLength={2048}
        />
        <Field
          label={provider?.baseUrl ? 'Base URL (optional)' : 'Base URL'}
          type="url"
          placeholder={provider?.baseUrl || 'http://127.0.0.1:11434/v1'}
          value={draft.baseUrl}
          onChange={(event) => edit({ baseUrl: event.target.value })}
          spellCheck={false}
          maxLength={1024}
        />
      </fieldset>

      {config.storage && <p className="px-1 text-xs text-muted-foreground">{STORAGE_LABEL[config.storage]}</p>}
      {config.warning && <p role="status" className="px-1 text-xs text-warn">{config.warning}</p>}
      {notice && (
        <p role="status" className={cn('flex items-start gap-2 px-1 text-sm', notice.ok ? 'text-text-secondary' : 'text-warn')}>
          {notice.ok
            ? <CircleCheck className="mt-0.5 size-4 shrink-0 text-ok" aria-hidden />
            : <TriangleAlert className="mt-0.5 size-4 shrink-0" aria-hidden />}
          {notice.text}
        </p>
      )}
      <div className="flex flex-wrap items-center gap-2">
        <Button variant="secondary" disabled={pending !== undefined} onClick={() => void submit('test')}>
          {pending === 'test' && <LoaderCircle className="motion-safe:animate-spin" aria-hidden />}
          {pending === 'test' ? 'Testing…' : 'Test connection'}
        </Button>
        <Button type="submit" disabled={pending !== undefined}>
          {pending === 'save' ? 'Saving…' : 'Save connection'}
        </Button>
      </div>
    </form>
  )
}
