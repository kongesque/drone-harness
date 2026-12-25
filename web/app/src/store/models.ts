import { create } from 'zustand'
import { sendCommand } from '@/commands/channel'
import type { ClientMessage, ModelSetup } from '@/events/types'
import { fetchModels } from '@/sources/models'

/** The model providers and models the flight server has: for the message box's menu and Settings. */
export interface ModelsStore {
  setup: ModelSetup | null
  load: () => Promise<void>
  /** Asks the server for a change, then reads what it has now. Returns why it was declined, or null. */
  change: (message: Extract<ClientMessage, { type: `provider.${string}` | `model.${string}` }>) => Promise<string | null>
}

export const useModelsStore = create<ModelsStore>()((set, get) => ({
  setup: null,
  load: async () => {
    const setup = await fetchModels()
    // One missed answer is no reason to empty the menu.
    if (setup) set({ setup })
  },
  change: async (message) => {
    const result = await sendCommand(message)
    await get().load()
    return result && !result.accepted ? (result.reason ?? 'The request was not sent.') : null
  },
}))
