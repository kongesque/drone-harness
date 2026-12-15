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

export function ModelSettingsButton({
  sessionConnected,
  modelId,
}: {
  sessionConnected?: boolean
  modelId?: string
} = {}) {
  const storeHasSession = useMissionStore((state) => state.mission.session !== null)
  const storeModel = useMissionStore((state) => state.mission.session?.model?.id)
  const hasSession = sessionConnected ?? storeHasSession
  const model = modelId !== undefined ? modelId : storeModel
  const displayName = model ? modelName(model) : null
  const needsSetup = hasSession && !displayName
  return (
    <Button
      variant="ghost"
      aria-label={displayName ? `Open settings for ${displayName}` : 'Set up model provider'}
      title={displayName ? `${displayName} · Open model settings` : 'Set up model provider in Settings → Models'}
      className="min-w-0 max-w-44 shrink gap-1.5 rounded-full pr-2 pl-3 font-normal"
      onClick={() => useLayoutStore.setState({ settingsOpen: true, settingsPage: 'models' })}
    >
      {needsSetup && <span className="size-1.5 shrink-0 rounded-full bg-warn" aria-hidden />}
      <span className="truncate">{displayName ?? 'Set up model'}</span>
      <ChevronDown className="size-3.5 text-muted-foreground" aria-hidden />
    </Button>
  )
}
