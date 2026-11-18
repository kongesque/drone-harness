import { useMissionStore } from '@/store/mission'

/**
 * The model that plans the run, as the flight server reports it (`session.started`). It is set on
 * the server (DRONE_HARNESS_MODEL), so this is a label, not a choice: the box never offers a model
 * the server would not use. Nothing shows when there is no server or no LLM.
 */
export function ModelLabel() {
  const model = useMissionStore((state) => state.mission.session?.model?.id)
  if (!model) return null
  return (
    <span
      title="The model that plans each run. It is set on the flight server."
      className="flex h-8 items-center px-3 text-text-secondary select-none"
    >
      {model}
    </span>
  )
}
