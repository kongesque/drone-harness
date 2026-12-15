export interface ProviderOption {
  id: string
  label: string
  baseUrl: string
  model: string
}

export interface ProviderDraft {
  provider: string
  model: string
  baseUrl: string
  apiKey: string
}

export interface ProviderConfig extends Omit<ProviderDraft, 'apiKey'> {
  providers: ProviderOption[]
  hasApiKey: boolean
  storage: 'keychain' | 'private-file' | 'environment' | null
  warning: string | null
}

const PROVIDER_PATH = '/api/ui/provider'

async function request<T>(path: string, draft?: ProviderDraft, signal?: AbortSignal): Promise<T> {
  let response: Response
  try {
    response = await fetch(path, draft ? {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(draft),
      signal,
    } : { signal })
  } catch {
    throw new Error('Could not reach the flight server.')
  }
  const body: unknown = await response.json().catch(() => null)
  if (!response.ok || body === null) {
    const error = typeof body === 'object' && body !== null && 'error' in body ? body.error : null
    throw new Error(typeof error === 'string' ? error : 'Could not load provider settings from the flight server.')
  }
  return body as T
}

export function loadProvider(signal: AbortSignal): Promise<ProviderConfig> {
  return request(PROVIDER_PATH, undefined, signal)
}

export function saveProvider(draft: ProviderDraft): Promise<ProviderConfig> {
  return request(PROVIDER_PATH, draft)
}

export function testProvider(draft: ProviderDraft): Promise<{ latencyMs: number }> {
  return request(PROVIDER_PATH + '/test', draft)
}
