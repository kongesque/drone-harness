import { useState } from 'react'
import { Button } from '@/components/ui/button'
import { Picker, type PickerChoice } from '@/components/ui/picker'
import type { PlanSetting, ThinkingEffort } from '@/events/types'
import { PLAN_LABEL } from '@/lib/evaluation'
import { modelName } from '@/lib/models'
import { fetchModels, type AvailableModel, type EvaluationList } from '@/sources/evaluation'
import { Choices, Row } from './parts'
import { request, usePolled } from './server'

const PLANS: readonly { value: PlanSetting; label: string }[] = [
  { value: 'harness', label: PLAN_LABEL.harness },
  { value: 'first-plan', label: PLAN_LABEL['first-plan'] },
]

const THINKING: readonly { value: ThinkingEffort; label: string }[] = [
  { value: 'instant', label: 'Instant' },
  { value: 'low', label: 'Low' },
  { value: 'high', label: 'High' },
  { value: 'max', label: 'Max' },
]

const SIZES = [
  { value: 'quick', label: 'Quick check', note: '3 flights' },
  { value: 'full', label: 'Full', note: '375 flights' },
] as const

type Size = (typeof SIZES)[number]['value']

/**
 * The models as a menu in two groups. One that cannot be used now is listed with the reason; when a
 * whole group shares one, its label says it once.
 */
function modelChoices(models: readonly AvailableModel[]): PickerChoice[] {
  return [false, true].flatMap((local) => {
    const group = models.filter((model) => model.local === local)
    const shared = group.length > 1 && group.every((model) => model.reason === group[0].reason) ? group[0].reason : null
    const name = local ? 'Local' : 'DeepSeek'
    return group.map((model) => ({
      value: model.id,
      label: modelName(model.id),
      group: shared ? `${name} (${shared})` : name,
      disabled: !model.available,
      note: shared ? undefined : (model.reason ?? undefined),
    }))
  })
}

const loadModels = () => fetchModels()
const once = () => null

/** Under the scene: starts a run. Every choice starts at the server's own setting. */
export function NewRun({
  server,
  onStarted,
  onDeclined,
}: {
  server: EvaluationList
  /** The server took it. The page closes the form when it knows the run. */
  onStarted: () => void
  onDeclined: (reason: string | null) => void
}) {
  const { value: models, reload } = usePolled('models', loadModels, once)
  const [modelChoice, setModel] = useState<string | null>(null)
  const [plan, setPlan] = useState<PlanSetting>(server.plan)
  const [thinking, setThinking] = useState<ThinkingEffort>(server.thinking ?? 'instant')
  const [size, setSize] = useState<Size>('quick')
  const [starting, setStarting] = useState(false)

  const usable = models?.filter((model) => model.available) ?? []
  const own = usable.find((model) => model.id === server.model) ?? usable[0]
  const model = models?.find((option) => option.id === modelChoice) ?? own ?? models?.find((option) => option.id === server.model) ?? models?.[0]
  const start = async () => {
    if (!model) return
    setStarting(true)
    onDeclined(null)
    const reason = await request({
      type: 'benchmark.start',
      size,
      model: { id: model.id },
      plan,
      thinking: model.local ? 'instant' : thinking,
    })
    onDeclined(reason)
    if (reason === null) onStarted()
    else setStarting(false)
  }
  return (
    <div className="divide-y-[0.5px] divide-border motion-safe:animate-in motion-safe:fade-in motion-safe:duration-150">
      <Row label="Model">
        <Picker
          label="Model"
          value={model?.id ?? ''}
          choices={modelChoices(models ?? [])}
          disabled={!models}
          onChange={setModel}
          onOpenChange={(open) => open && reload()}
          className="w-80"
        />
      </Row>
      <Row label="Plan">
        <Choices label="Plan" value={plan} onChange={setPlan} options={PLANS} />
      </Row>
      <Row label="Thinking">
        {model?.local ? (
          <span className="text-muted-foreground">Off for local models</span>
        ) : (
          <Choices label="Thinking" value={thinking} onChange={setThinking} options={THINKING} />
        )}
      </Row>
      <Row label="Size">
        <Choices label="Size" value={size} onChange={setSize} options={SIZES} />
      </Row>
      <div className="flex items-center justify-between gap-4 px-4 py-3">
        <span className="min-w-0 text-xs text-muted-foreground">
          {model && !model.available
            ? `${modelName(model.id)} cannot be used now. ${model.reason}.`
            : SIZES.find((option) => option.value === size)?.note}
        </span>
        <Button className="shrink-0" disabled={starting || !model?.available} onClick={() => void start()}>
          {starting ? 'Starting…' : 'Start'}
        </Button>
      </div>
    </div>
  )
}
