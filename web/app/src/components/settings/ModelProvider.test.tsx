import { renderToStaticMarkup } from 'react-dom/server'
import { beforeEach, describe, expect, it } from 'vitest'
import { ModelSettingsButton } from '@/components/composer/StartControls'
import { draftFrom, type ProviderConfig, type ProviderDraft } from '@/sources/provider'
import { useMissionStore } from '@/store/mission'
import { ModelProviderView, type ModelProviderViewProps } from './ModelProvider.tsx'

const PROVIDERS: ProviderConfig['providers'] = [
  { id: 'deepseek', label: 'DeepSeek', baseUrl: 'https://api.deepseek.com', model: 'deepseek-flash', thinkingModels: null },
  { id: 'openai', label: 'OpenAI', baseUrl: 'https://api.openai.com/v1', model: 'gpt-5.4-mini' },
  { id: 'compatible', label: 'OpenAI-compatible', baseUrl: '', model: '' },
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

function renderView(overrides: Partial<ModelProviderViewProps> & { config?: ProviderConfig; draft?: ProviderDraft } = {}) {
  const config = overrides.config ?? makeConfig()
  const draft = overrides.draft ?? draftFrom(config)
  return renderToStaticMarkup(
    <ModelProviderView
      config={config}
      draft={draft}
      onSelectProvider={() => {}}
      onEdit={() => {}}
      onReset={() => {}}
      onSubmit={() => {}}
      {...overrides}
    />,
  )
}

describe('ModelProviderView', () => {
  it('shows unconfigured status clearly when no model provider is saved yet', () => {
    const config = makeConfig({ hasApiKey: false, storage: null })
    const html = renderView({ config, draft: draftFrom(config) })

    expect(html).toContain('No model connected')
    expect(html).toContain('/dsl plans only')
    expect(html).toContain('Set up connection')
    expect(html).not.toContain('Reusing saved key')
  })

  it('emphasizes the active connection while editing a different provider', () => {
    const config = makeConfig({ provider: 'deepseek', model: 'deepseek-flash', storage: 'keychain' })
    const editedDraft: ProviderDraft = {
      provider: 'openai',
      model: 'gpt-5.4-mini',
      baseUrl: '',
      apiKey: '',
    }
    const html = renderView({ config, draft: editedDraft })

    // Active connection card still displays the live DeepSeek model and keychain storage.
    expect(html).toContain('Active connection')
    expect(html).toContain('deepseek-v4.1-flash')
    expect(html).toContain('API key saved in system keychain')

    // Edited draft clearly indicates unsaved changes and offers Reset.
    expect(html).toContain('Unsaved changes')
    expect(html).toContain('Reset')
    expect(html).toContain('Default: gpt-5.4-mini')
  })

  it('explains saved-key reuse and keeps the API key input masked', () => {
    const config = makeConfig()
    const cleanHtml = renderView({ config })
    expect(cleanHtml).toContain('Reusing saved key')
    expect(cleanHtml).toContain('Stored in the system keychain on this computer.')
    expect(cleanHtml).toContain('type="password"')
    expect(cleanHtml).not.toContain('type="text" value="sk-')
    expect(cleanHtml).toContain('All changes saved')

    // Typing a new key keeps it in a password input and offers Keep saved key without exposing plaintext UI controls.
    const replacingHtml = renderView({
      config,
      draft: { ...draftFrom(config), apiKey: 'sk-secret-replacement' },
    })
    expect(replacingHtml).toContain('Replacing saved key')
    expect(replacingHtml).toContain('Keep saved key')
    expect(replacingHtml).toContain('type="password"')

    // Changing the endpoint warns that the saved key will not be sent to another URL.
    const customEndpointHtml = renderView({
      config,
      draft: { ...draftFrom(config), baseUrl: 'https://gateway.example.com/v1' },
    })
    expect(customEndpointHtml).toContain('New key required for custom URL')
    expect(customEndpointHtml).toContain('For security, the saved key is only reused with https://api.deepseek.com.')
  })

  it('explains local loopback OpenAI-compatible endpoints', () => {
    const config = makeConfig()
    const html = renderView({
      config,
      draft: {
        provider: 'compatible',
        model: 'qwen2.5:14b',
        baseUrl: 'http://127.0.0.1:11434/v1',
        apiKey: '',
      },
    })

    expect(html).toContain('Optional on localhost')
    expect(html).toContain('Local loopback endpoint — HTTP is allowed and an API key is optional.')
    expect(html).not.toContain('Response mode')
  })

  it('starts in Instant mode and keeps the active mode visible while editing Thinking', () => {
    const config = makeConfig()
    const clean = renderView({ config })
    expect(clean).toMatch(/data-state="checked"[^>]*value="instant"/)
    expect(clean).toContain('Instant · https://api.deepseek.com')

    const edited = renderView({ config, draft: { ...draftFrom(config), thinking: true } })
    expect(edited).toMatch(/data-state="checked"[^>]*value="thinking"/)
    expect(edited).toContain('Instant · https://api.deepseek.com')
    expect(edited).toContain('Unsaved changes')
    expect(edited).not.toContain('All changes saved')
  })

  it('renders accessible pending, success, and error states', () => {
    const pendingHtml = renderView({ pending: 'test' })
    expect(pendingHtml).toContain('aria-busy="true"')
    expect(pendingHtml).toContain('Testing connection with DeepSeek (deepseek-v4.1-flash)…')
    expect(pendingHtml).toContain('Testing…')

    const successHtml = renderView({
      notice: { ok: true, text: 'Model replied in 118 ms. Save connection to use it for missions.' },
    })
    expect(successHtml).toContain('role="status"')
    expect(successHtml).toContain('Model replied in 118 ms. Save connection to use it for missions.')

    const errorHtml = renderView({
      fieldError: 'apiKey',
      notice: { ok: false, text: 'The provider rejected the API key.' },
    })
    expect(errorHtml).toContain('role="alert"')
    expect(errorHtml).toContain('aria-invalid="true"')
    expect(errorHtml).toContain('The provider rejected the API key.')
  })
})

describe('ModelSettingsButton composer shortcut', () => {
  beforeEach(() => {
    useMissionStore.getState().replace([])
  })

  it('prompts to set up a model when connected without an LLM and shows the display name once configured', () => {
    const offlineSession = useMissionStore.getState().mission.session
    const offlineHtml = renderToStaticMarkup(
      <ModelSettingsButton sessionConnected={offlineSession !== null} modelId={offlineSession?.model?.id} />,
    )
    expect(offlineHtml).toContain('Set up model')
    expect(offlineHtml).not.toContain('bg-warn')

    useMissionStore.getState().replace([
      {
        seq: 1,
        t: 0,
        type: 'session.started',
        schemaVersion: 1,
        mode: 'sim',
        llm: false,
        limits: { maxAltitudeCm: 250, minBatteryPct: 20 },
      },
    ])
    const unconfiguredSession = useMissionStore.getState().mission.session
    const unconfiguredHtml = renderToStaticMarkup(
      <ModelSettingsButton
        sessionConnected={unconfiguredSession !== null}
        modelId={unconfiguredSession?.model?.id}
      />,
    )
    expect(unconfiguredHtml).toContain('Set up model')
    expect(unconfiguredHtml).toContain('bg-warn')

    useMissionStore.getState().push([
      {
        seq: 2,
        t: 10,
        type: 'model.configured',
        model: { id: 'deepseek-flash' },
      },
    ])
    const configuredSession = useMissionStore.getState().mission.session
    const configuredHtml = renderToStaticMarkup(
      <ModelSettingsButton sessionConnected={configuredSession !== null} modelId={configuredSession?.model?.id} />,
    )
    expect(configuredHtml).toContain('deepseek-v4.1-flash')
    expect(configuredHtml).not.toContain('bg-warn')
  })
})
