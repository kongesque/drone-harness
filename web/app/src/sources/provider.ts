import type { ModelChoice, NextModel } from '@/events'

export interface ProviderOption {
  id: string
  label: string
  baseUrl: string
  model: string
  modelChoices?: { id: string; label: string }[]
  /** Models that offer Thinking mode; null means all of them. The composer offers the mode. */
  thinkingModels?: string[] | null
}

export interface ProviderDraft {
  provider: string
  model: string
  baseUrl: string
  apiKey: string
}

export type ProviderStorage = 'keychain' | 'private-file' | 'environment'

export interface ProviderConfig extends Omit<ProviderDraft, 'apiKey'> {
  providers: ProviderOption[]
  hasApiKey: boolean
  supportsThinking?: boolean
  storage: ProviderStorage | null
  warning: string | null
}

export type ProviderField = 'provider' | 'model' | 'apiKey' | 'baseUrl'

export interface ProviderValidationIssue {
  field: ProviderField
  message: string
}

export interface EndpointInspection {
  raw: string
  effective: string
  usingDefault: boolean
  valid: boolean
  scheme: string
  hostname: string
  loopback: boolean
  issue: string | null
}

export interface DraftSummary {
  isConfigured: boolean
  activeProvider: ProviderOption | undefined
  draftProvider: ProviderOption | undefined
  activeBaseUrl: string
  endpoint: EndpointInspection
  effectiveModel: string
  sameConnection: boolean
  savedKey: boolean
  savedKeyBlockedByEndpoint: boolean
  isLoopbackCompatible: boolean
  isDirty: boolean
  canSave: boolean
}

const PROVIDER_PATH = '/api/ui/provider'

function modelSupportsThinking(provider: ProviderOption | undefined, modelId: string): boolean {
  if (!provider) return false
  if (provider.thinkingModels === null) return true
  if (!provider.thinkingModels?.length) return false
  return provider.thinkingModels.includes(modelId.replace(/-\d{4}-\d{2}-\d{2}$/, ''))
}

export function configuredModel(config: ProviderConfig | undefined): NextModel | undefined {
  if (!config?.storage) return undefined
  const provider = config.providers.find((option) => option.id === config.provider)
  const rawChoices = provider?.modelChoices ?? []
  const choices: ModelChoice[] = rawChoices.map((choice) => ({
    id: choice.id,
    label: choice.label,
    ...(modelSupportsThinking(provider, choice.id) ? { supportsThinking: true } : {}),
  }))
  if (choices.length > 0 && !choices.some((choice) => choice.id === config.model)) {
    choices.push({
      id: config.model,
      label: config.model,
      ...(config.supportsThinking ? { supportsThinking: true } : {}),
    })
  }
  return {
    id: config.model,
    ...(config.supportsThinking ? { supportsThinking: true } : {}),
    ...(choices.length > 1 ? { choices } : {}),
  }
}

export function normalizeBaseUrl(url: string): string {
  return url.trim().replace(/\/+$/, '')
}

export function isLoopbackHost(rawHost: string): boolean {
  const host = rawHost.replace(/^\[|\]$/g, '').toLowerCase()
  if (!host) return false
  if (host === 'localhost' || host === '::1') return true
  const ipv4 = /^127\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})$/.exec(host)
  if (ipv4) {
    return ipv4.slice(1).every((part) => Number(part) <= 255)
  }
  if (/^::ffff:127\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})$/.test(host)) {
    return host
      .replace(/^::ffff:/, '')
      .split('.')
      .every((part) => Number(part) <= 255)
  }
  return /^::ffff:7f[0-9a-f]{2}:[0-9a-f]{1,4}$/.test(host)
}

export function inspectEndpoint(rawBaseUrl: string, defaultBaseUrl: string): EndpointInspection {
  const raw = normalizeBaseUrl(rawBaseUrl)
  const fallback = normalizeBaseUrl(defaultBaseUrl)
  const usingDefault = raw === '' && fallback !== ''
  const effective = raw || fallback

  if (!effective) {
    return {
      raw,
      effective: '',
      usingDefault: false,
      valid: false,
      scheme: '',
      hostname: '',
      loopback: false,
      issue: null,
    }
  }

  if (!/^[a-zA-Z][a-zA-Z\d+.-]*:\/\//.test(effective)) {
    return {
      raw,
      effective,
      usingDefault,
      valid: false,
      scheme: '',
      hostname: '',
      loopback: false,
      issue: 'Include https:// (or http:// on localhost), for example http://127.0.0.1:11434/v1.',
    }
  }

  // Match backend _parse_config rules: no whitespace, control chars, query, fragment, backslash, or embedded credentials.
  for (let i = 0; i < effective.length; i++) {
    const code = effective.charCodeAt(i)
    const ch = effective[i]
    if (code <= 32 || /\s/.test(ch) || ch === '?' || ch === '#' || ch === '\\') {
      return {
        raw,
        effective,
        usingDefault,
        valid: false,
        scheme: '',
        hostname: '',
        loopback: false,
        issue: 'Enter a base URL without spaces, credentials, a query, or a fragment.',
      }
    }
  }

  let parsed: URL
  try {
    parsed = new URL(effective)
  } catch {
    return {
      raw,
      effective,
      usingDefault,
      valid: false,
      scheme: '',
      hostname: '',
      loopback: false,
      issue: 'Enter a valid base URL without credentials, a query, or a fragment.',
    }
  }

  if (!parsed.hostname || parsed.username !== '' || parsed.password !== '') {
    return {
      raw,
      effective,
      usingDefault,
      valid: false,
      scheme: parsed.protocol,
      hostname: parsed.hostname,
      loopback: false,
      issue: 'Enter a base URL without embedded username or password credentials.',
    }
  }

  const loopback = isLoopbackHost(parsed.hostname)
  if (parsed.protocol !== 'https:' && !(parsed.protocol === 'http:' && loopback)) {
    return {
      raw,
      effective,
      usingDefault,
      valid: false,
      scheme: parsed.protocol,
      hostname: parsed.hostname,
      loopback,
      issue: 'Use HTTPS for remote endpoints. HTTP is allowed on localhost and 127.0.0.1.',
    }
  }

  return {
    raw,
    effective,
    usingDefault,
    valid: true,
    scheme: parsed.protocol,
    hostname: parsed.hostname,
    loopback,
    issue: null,
  }
}

export function draftFrom(config: ProviderConfig): ProviderDraft {
  return {
    provider: config.provider,
    model: config.model,
    baseUrl: config.baseUrl,
    apiKey: '',
  }
}

export function describeDraft(config: ProviderConfig, draft: ProviderDraft): DraftSummary {
  const isConfigured = config.storage !== null
  const activeProvider = config.providers.find((option) => option.id === config.provider)
  const draftProvider = config.providers.find((option) => option.id === draft.provider)
  const activeBaseUrl = normalizeBaseUrl(config.baseUrl) || normalizeBaseUrl(activeProvider?.baseUrl ?? '')
  const endpoint = inspectEndpoint(draft.baseUrl, draftProvider?.baseUrl ?? '')
  const effectiveModel = draft.model.trim() || (draftProvider?.model ?? '')

  const sameConnection =
    isConfigured &&
    draft.provider === config.provider &&
    endpoint.effective !== '' &&
    endpoint.effective === activeBaseUrl

  const savedKey = config.hasApiKey && sameConnection
  const savedKeyBlockedByEndpoint =
    isConfigured && config.hasApiKey && draft.provider === config.provider && !sameConnection

  const isLoopbackCompatible = draft.provider === 'compatible' && endpoint.valid && endpoint.loopback

  const isDirty =
    isConfigured &&
    (draft.provider !== config.provider ||
      effectiveModel !== config.model ||
      endpoint.effective !== activeBaseUrl ||
      draft.apiKey !== '')

  const canSave = isDirty || !isConfigured || config.storage === 'environment' || Boolean(config.warning)

  return {
    isConfigured,
    activeProvider,
    draftProvider,
    activeBaseUrl,
    endpoint,
    effectiveModel,
    sameConnection,
    savedKey,
    savedKeyBlockedByEndpoint,
    isLoopbackCompatible,
    isDirty,
    canSave,
  }
}

function isPrintableModel(model: string): boolean {
  if (!model || model.length > 160) return false
  for (let i = 0; i < model.length; i++) {
    const code = model.charCodeAt(i)
    if (code < 32 || code === 127 || /\s/.test(model[i])) return false
  }
  return true
}

function isValidAsciiKey(key: string): boolean {
  if (key.length > 2048) return false
  for (let i = 0; i < key.length; i++) {
    const code = key.charCodeAt(i)
    if (code < 33 || code > 126) return false
  }
  return true
}

export function validateDraft(config: ProviderConfig, draft: ProviderDraft): ProviderValidationIssue | null {
  const summary = describeDraft(config, draft)
  if (!summary.draftProvider) {
    return { field: 'provider', message: 'Choose a model provider.' }
  }

  if (!summary.effectiveModel) {
    return { field: 'model', message: 'Enter the model ID used by your provider.' }
  }
  if (!isPrintableModel(summary.effectiveModel)) {
    return { field: 'model', message: 'Enter a model ID without spaces or control characters.' }
  }

  if (!summary.endpoint.effective) {
    return {
      field: 'baseUrl',
      message: 'Enter the base URL for this provider (for example http://127.0.0.1:11434/v1).',
    }
  }
  if (!summary.endpoint.valid) {
    return {
      field: 'baseUrl',
      message: summary.endpoint.issue ?? 'Enter a base URL without credentials, a query, or a fragment.',
    }
  }

  const key = draft.apiKey.trim()
  if ((draft.apiKey !== '' && key === '') || (key && !isValidAsciiKey(key))) {
    return { field: 'apiKey', message: 'Enter an API key without spaces or control characters.' }
  }
  if (!key && !summary.savedKey && !summary.isLoopbackCompatible) {
    return {
      field: 'apiKey',
      message: summary.savedKeyBlockedByEndpoint
        ? 'Enter an API key for this endpoint.'
        : 'Enter an API key for this provider and base URL.',
    }
  }

  return null
}

async function request<T>(
  path: string,
  fallbackError: string,
  draft?: ProviderDraft,
  signal?: AbortSignal,
  fetcher: typeof fetch = fetch,
): Promise<T> {
  let response: Response
  try {
    response = await fetcher(
      path,
      draft
        ? {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(draft),
            signal,
          }
        : { signal },
    )
  } catch {
    throw new Error('Could not reach the flight server.')
  }
  const body: unknown = await response.json().catch(() => null)
  if (!response.ok || body === null) {
    const error = typeof body === 'object' && body !== null && 'error' in body ? body.error : null
    if (typeof error === 'string' && error) throw new Error(error)
    if (body === null && response.status >= 500) {
      throw new Error('Could not reach the flight server.')
    }
    throw new Error(fallbackError)
  }
  return body as T
}

export function loadProvider(signal?: AbortSignal, fetcher: typeof fetch = fetch): Promise<ProviderConfig> {
  return request(PROVIDER_PATH, 'Could not load provider settings from the flight server.', undefined, signal, fetcher)
}

export function saveProvider(draft: ProviderDraft, fetcher: typeof fetch = fetch): Promise<ProviderConfig> {
  return request(PROVIDER_PATH, 'Could not save provider settings to the flight server.', draft, undefined, fetcher)
}

export function testProvider(draft: ProviderDraft, fetcher: typeof fetch = fetch): Promise<{ latencyMs: number }> {
  return request(PROVIDER_PATH + '/test', 'Could not complete the model connection test.', draft, undefined, fetcher)
}
