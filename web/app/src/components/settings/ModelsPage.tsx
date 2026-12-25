import { useEffect, useState, type FormEvent, type InputHTMLAttributes } from 'react'
import { Plus, Search } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Picker } from '@/components/ui/picker'
import { FOCUS_RING, HOVER_TRANSITION } from '@/components/ui/surface'
import { Switch } from '@/components/ui/switch'
import type { ModelInfo, ModelSetup, ProviderInfo } from '@/events/types'
import { offered } from '@/lib/models'
import { cn } from '@/lib/utils'
import { useModelsStore } from '@/store/models'
import { Group, Row } from './parts'

/** A provider with more models than this shows the ones turned on, and a search for the rest. */
const LONG_LIST = 10
const MOST_FOUND = 30
const OTHER = 'other'

/** A small text button beside a group's heading. */
const HEADING_ACTION = cn(
  '-mx-1.5 rounded-inset px-1.5 text-xs text-text-secondary hover:text-foreground',
  HOVER_TRANSITION,
  FOCUS_RING,
)

function Warning({ children }: { children: string }) {
  return (
    <span role="status" className="text-warn">
      {children}
    </span>
  )
}

function Field({ label, ...input }: { label: string } & InputHTMLAttributes<HTMLInputElement>) {
  return (
    <label className="flex min-h-12 items-center justify-between px-4 py-2">
      <span className="shrink-0">{label}</span>
      <input
        spellCheck={false}
        autoCapitalize="off"
        autoCorrect="off"
        autoComplete="off"
        className={cn('h-8 w-[calc(100%-6rem)] max-w-72 min-w-0 rounded-row bg-muted px-3 placeholder:text-muted-foreground', FOCUS_RING)}
        {...input}
      />
    </label>
  )
}

/** The key is written here and never read back: the server only says whether it has one. */
function KeyField({ value, onChange, placeholder }: { value: string; onChange: (value: string) => void; placeholder: string }) {
  return (
    <Field
      label="API key"
      type="password"
      // Browsers offer to save a password field unless it is a new one.
      autoComplete="new-password"
      value={value}
      placeholder={placeholder}
      onChange={(event) => onChange(event.target.value)}
    />
  )
}

/** Sends one change at a time, and holds why the last one was declined. */
function useChange() {
  const change = useModelsStore((state) => state.change)
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)
  const send = async (message: Parameters<typeof change>[0]) => {
    setBusy(true)
    setProblem(null)
    const declined = await change(message)
    setBusy(false)
    setProblem(declined)
    return declined === null
  }
  return { busy, problem, send }
}

function ModelRow({ model, onTurn }: { model: ModelInfo; onTurn: (on: boolean) => void }) {
  return (
    <Row
      label={
        <span className="flex min-w-0 items-baseline gap-2">
          <span className="truncate" title={model.name}>
            {model.name}
          </span>
          {model.detail && <span className="shrink-0 text-xs text-muted-foreground">{model.detail}</span>}
        </span>
      }
    >
      <Switch checked={model.on} onCheckedChange={onTurn} aria-label={model.name} />
    </Row>
  )
}

/** One provider: its models with a switch each, and its address and key while they are edited. */
function Provider({ provider }: { provider: ProviderInfo }) {
  const { busy, problem, send } = useChange()
  const [editing, setEditing] = useState(false)
  const [url, setUrl] = useState('')
  const [key, setKey] = useState('')
  const [query, setQuery] = useState('')
  // A model turned off stays in a long list until the page is left, so a slip is easy to undo.
  const [touched, setTouched] = useState<readonly string[]>([])

  const { models } = provider
  const long = models.length > LONG_LIST
  const words = query.toLowerCase().split(/\s+/).filter(Boolean)
  const found = !long
    ? models
    : words.length > 0
      ? models.filter((model) => words.every((word) => `${model.name} ${model.id}`.toLowerCase().includes(word)))
      : models.filter((model) => model.on || touched.includes(model.id))
  const shown = long ? found.slice(0, MOST_FOUND) : found

  const edit = () => {
    setUrl(provider.url)
    setKey('')
    setEditing(!editing)
  }
  const save = async (event: FormEvent) => {
    event.preventDefault()
    if (await send({ type: 'provider.connect', id: provider.id, url, key })) setEditing(false)
  }

  const trouble = problem ?? provider.problem
  const note = trouble ? (
    <Warning>{trouble}</Warning>
  ) : models.length === 0 ? (
    'No models yet.'
  ) : found.length > shown.length ? (
    `${found.length - shown.length} more. Type more of the name.`
  ) : words.length > 0 && found.length === 0 ? (
    'No models match.'
  ) : long && shown.length === 0 ? (
    'Search for a model, then turn it on.'
  ) : undefined

  return (
    <Group
      label={provider.name}
      action={
        <button type="button" aria-label={`Edit ${provider.name}`} aria-expanded={editing} className={HEADING_ACTION} onClick={edit}>
          {editing ? 'Cancel' : 'Edit'}
        </button>
      }
      note={note}
    >
      {editing && (
        <form className="divide-y-[0.5px] divide-border" onSubmit={(event) => void save(event)}>
          <Field label="Address" value={url} onChange={(event) => setUrl(event.target.value)} />
          <KeyField
            value={key}
            onChange={setKey}
            placeholder={provider.key === 'saved' ? 'Saved' : provider.key === '.env' ? 'Set in .env' : 'None'}
          />
          <div className="flex min-h-12 items-center justify-between gap-2 px-4 py-2">
            <Button
              variant="secondary"
              className="font-normal text-danger"
              disabled={busy}
              onClick={() => void send({ type: 'provider.remove', id: provider.id })}
            >
              Remove
            </Button>
            <Button type="submit" disabled={busy}>
              {busy ? 'Connecting…' : 'Save'}
            </Button>
          </div>
        </form>
      )}
      {!editing && long && (
        <div className="flex h-12 items-center gap-3 px-4">
          <Search className="size-4 shrink-0 text-muted-foreground" aria-hidden />
          <input
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder={`Search ${models.length} models`}
            aria-label={`Search ${provider.name} models`}
            className="min-w-0 flex-1 bg-transparent outline-none placeholder:text-muted-foreground"
          />
        </div>
      )}
      {!editing &&
        shown.map((model) => (
          <ModelRow
            key={model.id}
            model={model}
            onTurn={(on) => {
              setTouched((ids) => [...ids, model.id])
              void send({ type: 'model.turn', id: model.id, on })
            }}
          />
        ))}
    </Group>
  )
}

/** The form for a new provider: one of the known ones, or any service with an OpenAI-compatible API. */
function AddProvider({ presets, onClose }: { presets: ModelSetup['presets']; onClose: () => void }) {
  const { busy, problem, send } = useChange()
  const [preset, setPreset] = useState(presets[0]?.id ?? OTHER)
  const [name, setName] = useState('')
  const [url, setUrl] = useState('')
  const [key, setKey] = useState('')
  const known = presets.find((option) => option.id === preset)

  const connect = async (event: FormEvent) => {
    event.preventDefault()
    if (await send({ type: 'provider.connect', preset, name, url, key })) onClose()
  }

  return (
    <Group
      label="New provider"
      note={
        problem ? (
          <Warning>{problem}</Warning>
        ) : known ? (
          'The key stays on the flight server’s computer.'
        ) : (
          'Works with any service that has an OpenAI-compatible API.'
        )
      }
    >
      <form className="divide-y-[0.5px] divide-border" onSubmit={(event) => void connect(event)}>
        <Row label="Provider">
          <Picker
            label="Provider"
            value={preset}
            choices={[...presets.map(({ id, name }) => ({ value: id, label: name })), { value: OTHER, label: 'Other' }]}
            onChange={(value) => {
              setPreset(value)
              setUrl('')
            }}
          />
        </Row>
        {!known && <Field label="Name" value={name} maxLength={40} onChange={(event) => setName(event.target.value)} />}
        {!known?.needsKey && (
          <Field
            label="Address"
            value={url}
            placeholder={known?.url ?? 'http://localhost:8000/v1'}
            onChange={(event) => setUrl(event.target.value)}
          />
        )}
        <KeyField value={key} onChange={setKey} placeholder={known?.needsKey ? '' : 'Optional'} />
        <div className="flex min-h-12 items-center justify-end gap-2 px-4 py-2">
          <Button variant="ghost" className="font-normal" onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" disabled={busy}>
            {busy ? 'Connecting…' : 'Connect'}
          </Button>
        </div>
      </form>
    </Group>
  )
}

function DefaultModel({ setup }: { setup: ModelSetup }) {
  const { busy, problem, send } = useChange()
  const models = offered(setup).flatMap((provider) => provider.models)
  return (
    <Group
      label="Missions"
      note={problem ? <Warning>{problem}</Warning> : 'You can pick another model in the message box.'}
    >
      <Row label="Default">
        <Picker
          label="Default model"
          value={setup.default ?? ''}
          choices={models.map(({ id, name }) => ({ value: id, label: name }))}
          disabled={busy || models.length === 0}
          onChange={(id) => void send({ type: 'model.default', id })}
        />
      </Row>
    </Group>
  )
}

/**
 * The models that plan missions: the default one, each provider with a switch per model, and a way
 * to add a provider. The server keeps all of it, keys included. Opening the page asks every
 * provider for its models again, so one just downloaded with Ollama is there.
 */
export function ModelsPage() {
  const setup = useModelsStore((state) => state.setup)
  const [adding, setAdding] = useState(false)

  useEffect(() => {
    const { load, change } = useModelsStore.getState()
    void load().then(() => {
      for (const { id } of useModelsStore.getState().setup?.providers ?? []) void change({ type: 'provider.refresh', id })
    })
  }, [])

  if (!setup) return <p className="px-4 text-text-secondary">The flight server is not answering.</p>
  return (
    <>
      <DefaultModel setup={setup} />
      {setup.providers.map((provider) => (
        <Provider key={provider.id} provider={provider} />
      ))}
      {adding ? (
        <AddProvider presets={setup.presets} onClose={() => setAdding(false)} />
      ) : (
        <Button variant="secondary" className="font-normal" onClick={() => setAdding(true)}>
          <Plus aria-hidden />
          Add provider
        </Button>
      )}
    </>
  )
}
