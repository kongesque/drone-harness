import { describe, expect, it, vi } from 'vitest'
import {
  describeDraft,
  draftFrom,
  inspectEndpoint,
  isLoopbackHost,
  loadProvider,
  saveProvider,
  supportsThinking,
  testProvider,
  validateDraft,
  type ProviderConfig,
} from './provider.ts'

const PROVIDERS: ProviderConfig['providers'] = [
  { id: 'deepseek', label: 'DeepSeek', baseUrl: 'https://api.deepseek.com', model: 'deepseek-flash', thinkingModels: null },
  { id: 'openai', label: 'OpenAI', baseUrl: 'https://api.openai.com/v1', model: 'gpt-5.4-mini', thinkingModels: ['gpt-5.4-mini'] },
  { id: 'compatible', label: 'OpenAI-compatible', baseUrl: '', model: '', thinkingModels: [] },
]

function makeConfig(overrides: Partial<ProviderConfig> = {}): ProviderConfig {
  return {
    provider: 'deepseek',
    model: 'deepseek-flash',
    baseUrl: '',
    hasApiKey: true,
    storage: 'keychain',
    warning: null,
    providers: PROVIDERS,
    ...overrides,
  }
}

describe('provider API client', () => {
  it('loads, tests, and saves provider settings over the existing routes', async () => {
    const config = makeConfig()
    const fetcher = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      if (input === '/api/ui/provider' && !init?.method) {
        return Response.json(config)
      }
      if (input === '/api/ui/provider/test' && init?.method === 'POST') {
        return Response.json({ latencyMs: 142 })
      }
      if (input === '/api/ui/provider' && init?.method === 'POST') {
        return Response.json({ ...config, provider: 'openai', model: 'gpt-5.4-mini' })
      }
      return new Response('Not found', { status: 404 })
    }) as unknown as typeof fetch

    const controller = new AbortController()
    expect(await loadProvider(controller.signal, fetcher)).toEqual(config)

    const draft = { provider: 'openai', model: 'gpt-5.4-mini', baseUrl: '', apiKey: 'sk-test-123' }
    expect(await testProvider(draft, fetcher)).toEqual({ latencyMs: 142 })
    expect(await saveProvider(draft, fetcher)).toMatchObject({ provider: 'openai', model: 'gpt-5.4-mini' })
  })

  it('surfaces backend error messages and offline failures cleanly', async () => {
    const badKey = (async () =>
      Response.json({ error: 'The provider rejected the API key.' }, { status: 502 })) as unknown as typeof fetch
    await expect(
      testProvider({ provider: 'deepseek', model: 'deepseek-flash', baseUrl: '', apiKey: 'bad' }, badKey),
    ).rejects.toThrow('The provider rejected the API key.')

    const proxyDown = (async () => new Response('Bad Gateway', { status: 502 })) as unknown as typeof fetch
    await expect(
      saveProvider({ provider: 'deepseek', model: 'deepseek-flash', baseUrl: '', apiKey: 'sk-1' }, proxyDown),
    ).rejects.toThrow('Could not reach the flight server.')

    const offline = (async () => {
      throw new TypeError('Failed to fetch')
    }) as unknown as typeof fetch
    await expect(loadProvider(new AbortController().signal, offline)).rejects.toThrow(
      'Could not reach the flight server.',
    )
  })
})

describe('endpoint inspection and loopback detection', () => {
  it('identifies loopback hosts accurately', () => {
    expect(isLoopbackHost('localhost')).toBe(true)
    expect(isLoopbackHost('127.0.0.1')).toBe(true)
    expect(isLoopbackHost('127.0.1.1')).toBe(true)
    expect(isLoopbackHost('[::1]')).toBe(true)
    expect(isLoopbackHost('::1')).toBe(true)
    expect(isLoopbackHost('192.168.1.10')).toBe(false)
    expect(isLoopbackHost('api.deepseek.com')).toBe(false)
  })

  it('accepts HTTPS for remote hosts and HTTP only on loopback', () => {
    expect(inspectEndpoint('', 'https://api.deepseek.com')).toMatchObject({
      usingDefault: true,
      effective: 'https://api.deepseek.com',
      valid: true,
      issue: null,
    })

    expect(inspectEndpoint('http://127.0.0.1:11434/v1/', '')).toMatchObject({
      effective: 'http://127.0.0.1:11434/v1',
      valid: true,
      loopback: true,
      issue: null,
    })

    expect(inspectEndpoint('http://remote.example.com/v1', '')).toMatchObject({
      valid: false,
      loopback: false,
      issue: 'Use HTTPS for remote endpoints. HTTP is allowed on localhost and 127.0.0.1.',
    })

    expect(inspectEndpoint('localhost:11434/v1', '')).toMatchObject({
      valid: false,
      issue: 'Include https:// (or http:// on localhost), for example http://127.0.0.1:11434/v1.',
    })

    expect(inspectEndpoint('https://user:secret@example.com/v1', '')).toMatchObject({
      valid: false,
    })

    expect(inspectEndpoint('https://example.com/v1?token=1', '')).toMatchObject({
      valid: false,
    })
  })
})

describe('describeDraft and validateDraft', () => {
  it('offers Thinking for supported models and enables saving a mode-only edit', () => {
    const [deepseek, openai, compatible] = PROVIDERS
    expect(supportsThinking(deepseek, 'deepseek-flash')).toBe(true)
    expect(supportsThinking(openai, '')).toBe(true)
    expect(supportsThinking(openai, 'gpt-5.4-mini-2026-03-17')).toBe(true)
    expect(supportsThinking(openai, 'gpt-4.1')).toBe(false)
    expect(supportsThinking(compatible, 'gpt-5.4-mini')).toBe(false)

    const config = makeConfig({ thinking: true })
    expect(draftFrom(config).thinking).toBe(true)
    expect(describeDraft(config, { ...draftFrom(config), thinking: false })).toMatchObject({
      isDirty: true, hasEditsFromInitial: true, canSave: true, savedKey: true,
    })
  })

  it('distinguishes unconfigured state from an active saved connection', () => {
    const unconfigured = makeConfig({ hasApiKey: false, storage: null })
    const initial = describeDraft(unconfigured, draftFrom(unconfigured))
    expect(initial.isConfigured).toBe(false)
    expect(initial.isDirty).toBe(false)
    expect(initial.canSave).toBe(true)
    expect(validateDraft(unconfigured, draftFrom(unconfigured))).toEqual({
      field: 'apiKey',
      message: 'Enter an API key for this provider and base URL.',
    })

    const active = makeConfig({ storage: 'keychain' })
    const clean = describeDraft(active, draftFrom(active))
    expect(clean.isConfigured).toBe(true)
    expect(clean.savedKey).toBe(true)
    expect(clean.isDirty).toBe(false)
    expect(clean.canSave).toBe(false)
    expect(validateDraft(active, draftFrom(active))).toBeNull()
  })

  it('allows saving environment-loaded configs straight into app storage', () => {
    const envConfig = makeConfig({ storage: 'environment' })
    const summary = describeDraft(envConfig, draftFrom(envConfig))
    expect(summary.isConfigured).toBe(true)
    expect(summary.savedKey).toBe(true)
    expect(summary.isDirty).toBe(false)
    expect(summary.canSave).toBe(true)
  })

  it('reuses the saved key on the same normalized endpoint and blocks reuse on a different endpoint', () => {
    const config = makeConfig()
    const explicitSameUrl = { ...draftFrom(config), baseUrl: 'https://api.deepseek.com/' }
    expect(describeDraft(config, explicitSameUrl)).toMatchObject({
      savedKey: true,
      savedKeyBlockedByEndpoint: false,
      isDirty: false,
    })
    expect(validateDraft(config, explicitSameUrl)).toBeNull()

    const differentUrl = { ...draftFrom(config), baseUrl: 'https://proxy.example.com/v1' }
    expect(describeDraft(config, differentUrl)).toMatchObject({
      savedKey: false,
      savedKeyBlockedByEndpoint: true,
      isDirty: true,
      canSave: true,
    })
    expect(validateDraft(config, differentUrl)).toEqual({
      field: 'apiKey',
      message: 'Enter an API key for this custom endpoint, or restore the saved endpoint to reuse the stored key.',
    })
  })

  it('allows local loopback OpenAI-compatible endpoints without an API key', () => {
    const config = makeConfig()
    const localDraft = {
      provider: 'compatible',
      model: 'qwen2.5:14b',
      baseUrl: 'http://localhost:11434/v1',
      apiKey: '',
    }
    expect(describeDraft(config, localDraft)).toMatchObject({
      savedKey: false,
      isLoopbackCompatible: true,
      isDirty: true,
      canSave: true,
    })
    expect(validateDraft(config, localDraft)).toBeNull()

    const remoteCompatible = { ...localDraft, baseUrl: 'https://llm.example.com/v1' }
    expect(describeDraft(config, remoteCompatible).isLoopbackCompatible).toBe(false)
    expect(validateDraft(config, remoteCompatible)).toEqual({
      field: 'apiKey',
      message: 'Enter an API key for this provider and base URL.',
    })
  })

  it('rejects whitespace in model IDs and API keys', () => {
    const config = makeConfig()
    expect(validateDraft(config, { ...draftFrom(config), model: 'bad model' })).toEqual({
      field: 'model',
      message: 'Enter a model ID without spaces or control characters.',
    })
    expect(validateDraft(config, { ...draftFrom(config), apiKey: '   ' })).toEqual({
      field: 'apiKey',
      message: 'Enter an API key without spaces or control characters.',
    })
    expect(validateDraft(config, { ...draftFrom(config), apiKey: 'sk-with space' })).toEqual({
      field: 'apiKey',
      message: 'Enter an API key without spaces or control characters.',
    })
  })
})
