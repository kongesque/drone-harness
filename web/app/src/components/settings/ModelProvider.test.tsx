import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import {
  ModelSettingsButton,
  ResponseModePicker,
} from '@/components/composer/StartControls'
import { draftFrom, type ProviderConfig, type ProviderDraft } from '@/sources/provider'
import { ModelProviderView, type ModelProviderViewProps } from './ModelProvider.tsx'

const PROVIDERS: ProviderConfig['providers'] = [
  {
    id: 'deepseek', label: 'DeepSeek', baseUrl: 'https://api.deepseek.com', model: 'deepseek-flash', thinkingModels: null,
    modelChoices: [{ id: 'deepseek-flash', label: 'DeepSeek V4.1 Flash' }, { id: 'deepseek-v4-pro', label: 'DeepSeek V4 Pro' }],
  },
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
      onSubmit={() => {}}
      {...overrides}
    />,
  )
}

describe('ModelProviderView', () => {
  it('shows only the connection fields and actions', () => {
    const html = renderView()
    for (const label of ['Provider', 'Model', 'API key', 'Endpoint', 'Test connection', 'Save']) {
      expect(html).toContain(label)
    }
    expect(html).toContain('aria-label="Provider: DeepSeek"')
    expect(html).toContain('placeholder="deepseek-flash"')
    expect(html).toContain('placeholder="https://api.deepseek.com"')
    // No response mode, summaries, or badges: the mode is chosen in the composer.
    for (const gone of ['Response mode', 'Thinking', 'Instant', 'Active connection', 'Reset', 'keychain']) {
      expect(html).not.toContain(gone)
    }
  })

  it('says when no model is connected', () => {
    const config = makeConfig({ hasApiKey: false, storage: null })
    const html = renderView({ config })
    expect(html).toContain('Not connected. Natural-language missions need a model.')
    expect(html).toContain('placeholder="Required"')
    expect(html).not.toContain('disabled=""') // Save is available for a first connection
  })

  it('keeps the key masked and only reuses the saved key for its own endpoint', () => {
    const config = makeConfig()
    const clean = renderView({ config })
    expect(clean).toContain('type="password"')
    expect(clean).toContain('placeholder="Saved key"')
    expect(clean).toMatch(/type="submit"[^>]*disabled=""/) // nothing to save

    const replacing = renderView({ config, draft: { ...draftFrom(config), apiKey: 'sk-secret-replacement' } })
    expect(replacing).toContain('type="password"')
    expect(replacing).toContain('Unsaved changes')

    const otherEndpoint = renderView({ config, draft: { ...draftFrom(config), baseUrl: 'https://gateway.example.com/v1' } })
    expect(otherEndpoint).toContain('placeholder="Required"')
    expect(otherEndpoint).toContain('The saved key is only sent to https://api.deepseek.com.')
  })

  it('makes the key optional for a local compatible server', () => {
    const html = renderView({
      draft: { provider: 'compatible', model: 'qwen2.5:14b', baseUrl: 'http://127.0.0.1:11434/v1', apiKey: '' },
    })
    expect(html).toContain('aria-label="Provider: OpenAI-compatible"')
    expect(html).toContain('placeholder="Optional on localhost"')
  })

  it('reports pending, success, and error states accessibly', () => {
    const pending = renderView({ pending: 'test' })
    expect(pending).toContain('aria-busy="true"')
    expect(pending).toContain('Testing…')
    expect(pending).toMatch(/<fieldset disabled=""/)

    const success = renderView({ notice: { ok: true, text: 'Replied in 118 ms.' } })
    expect(success).toMatch(/role="status"[^>]*>Replied in 118 ms\./)

    const error = renderView({ fieldError: 'apiKey', notice: { ok: false, text: 'The provider rejected the API key.' } })
    expect(error).toContain('role="alert"')
    expect(error).toMatch(/aria-invalid="true" aria-describedby="[^"]*-status"/)
    expect(error).toContain('The provider rejected the API key.')

    const warning = renderView({ config: makeConfig({ warning: 'Saved provider settings could not be read.' }) })
    expect(warning).toContain('Saved provider settings could not be read.')
  })
})

describe('composer model control', () => {
  it('prompts to set up a model when connected without one, and names a configured model', () => {
    expect(renderToStaticMarkup(<ModelSettingsButton sessionConnected={false} />)).not.toContain('bg-warn')
    const unconfigured = renderToStaticMarkup(<ModelSettingsButton sessionConnected modelId="" />)
    expect(unconfigured).toContain('Set up model')
    expect(unconfigured).toContain('bg-warn')
    const configured = renderToStaticMarkup(<ModelSettingsButton sessionConnected modelId="deepseek-flash" />)
    expect(configured).toContain('deepseek-v4.1-flash')
    expect(configured).not.toContain('bg-warn')
  })

  it('labels the slider trigger with the current effort and model', () => {
    const instant = renderToStaticMarkup(<ResponseModePicker modelId="deepseek-flash" mode="instant" onModeChange={() => {}} />)
    expect(instant).toContain('aria-label="Thinking effort: Instant"')
    expect(instant).toContain('title="deepseek-v4.1-flash · Instant"')
    expect(instant).toContain('aria-haspopup="dialog"')
    expect(renderToStaticMarkup(<ResponseModePicker modelId="gpt-5.4" mode="max" onModeChange={() => {}} />)).toContain(
      'aria-label="Thinking effort: Max"',
    )
  })
})
