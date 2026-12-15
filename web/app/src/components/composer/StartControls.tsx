import { ChevronDown } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { modelName } from '@/lib/models'
import { useLayoutStore } from '@/store/layout'
import { useMissionStore } from '@/store/mission'

/** A run keeps the model it started with, even when the active provider changes. */
export function ModelLabel() {
  const model = useMissionStore((state) => state.mission.runs[state.mission.runOrder.at(-1) ?? '']?.model?.id)
  if (!model) return null
  return (
    <span title={modelName(model)} className="block max-w-40 truncate px-3 leading-8 text-text-secondary">
      {modelName(model)}
    </span>
  )
}

export function ModelSettingsButton() {
  const model = useMissionStore((state) => state.mission.session?.model?.id)
  return (
    <Button
      variant="ghost"
      aria-label={model ? `Open settings for ${modelName(model)}` : 'Set up model provider'}
      className="min-w-0 max-w-44 gap-1 rounded-full pr-2 pl-3 font-normal"
      onClick={() => useLayoutStore.setState({ settingsOpen: true, settingsPage: 'models' })}
    >
      <span className="truncate">{model ? modelName(model) : 'Set up model'}</span>
      <ChevronDown className="size-3.5" aria-hidden />
    </Button>
  )
}
