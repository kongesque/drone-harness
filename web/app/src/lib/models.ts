/**
 * The models the start box offers. The picker is only a control for now: the choice is kept in the
 * UI and nothing is sent to the flight server, which plans with the model it was started with.
 * `serverId` is that model's id as the server reports it in `session.started`, so the run box can
 * show the same name; a model without one is not connected.
 */
export interface ModelOption {
  /** The name shown in the box. */
  id: string
  serverId?: string
}

export const MODELS: readonly ModelOption[] = [
  { id: 'deepseek-v4.1-flash', serverId: 'deepseek-flash' },
  // A stand-in: listed so the picker shows the choice, but nothing is connected to it yet.
  { id: 'gemma4:e4b' },
]

export const DEFAULT_MODEL = MODELS[0].id

/** The name to show for the id the flight server reports. An id the list does not know shows as is. */
export function modelName(serverId: string): string {
  return MODELS.find((model) => model.serverId === serverId)?.id ?? serverId
}
