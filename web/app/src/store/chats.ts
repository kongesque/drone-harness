import { create } from 'zustand'
import { sendCommand, type SendResult } from '@/commands/channel'
import { createLiveChannel } from '@/commands/live'
import { parseRoute } from '@/lib/routes'
import { fetchChats, type ChatSummary } from '@/sources/chats'
import { useMissionStore } from './mission'

/**
 * The saved missions the sidebar lists, as the flight server reports them. The server owns them;
 * this is a copy, refreshed when a live run starts or finishes and after a rename or delete.
 */
export interface ChatsStore {
  /** The server answered at least once. */
  loaded: boolean
  /** The server saves missions. */
  saving: boolean
  /** The mission being opened, until its events have arrived. The page before it stays on screen meanwhile. */
  opening: string | null
  /** Opening takes long enough to say so: the page before is replaced by a loading circle. */
  openingLate: boolean
  /** How often a mission was put on screen. Each time starts a new thread, whose history is just there. */
  shown: number
  /** How often it was another mission, which starts with a new message box too. */
  opened: number
  /** Why the last mission could not be opened, for the sidebar. */
  openError: string | null
  /** The chat new runs go into on the server, or null until the next run opens one. */
  current: string | null
  chats: ChatSummary[]
  refresh: () => Promise<void>
  rename: (id: string, title: string) => Promise<SendResult>
  remove: (id: string) => Promise<SendResult>
  /** Deletes every saved mission, including any beyond the ones listed. */
  removeAll: () => Promise<SendResult>
}

/**
 * Chat requests always go to the flight server, even while a replay is open (the replay
 * stand-in would decline them), so a saved mission can be renamed or deleted from anywhere.
 */
const server = createLiveChannel()

async function request(message: Parameters<typeof sendCommand>[0]): Promise<SendResult> {
  return (await server.send(message)) ?? { accepted: true }
}

function initialOpening(): string | null {
  try {
    const route = parseRoute(window.location.pathname)
    return route.kind === 'chat' ? route.id : null
  } catch {
    return null
  }
}

export const useChatsStore = create<ChatsStore>()((set, get) => ({
  loaded: false,
  saving: false,
  // Loading `/c/<id>` starts out opening that mission, so the first paint shows the loading circle.
  opening: initialOpening(),
  openingLate: initialOpening() !== null,
  shown: 0,
  opened: 0,
  openError: null,
  current: null,
  chats: [],
  refresh: async () => {
    try {
      const list = await fetchChats()
      set({ loaded: true, ...list })
    } catch {
      // Keep the last list; the server may be restarting. Stop waiting for a first answer.
      set((state) => (state.loaded ? state : { loaded: true }))
    }
  },
  rename: async (id, title) => {
    const trimmed = title.trim()
    const before = get().chats
    if (!trimmed) return { accepted: false, reason: 'Enter a name.' }
    set({ chats: before.map((chat) => (chat.id === id ? { ...chat, title: trimmed } : chat)) })
    const result = await request({ type: 'chat.rename', chatId: id, title: trimmed })
    if (!result.accepted) set({ chats: before })
    void get().refresh()
    return result
  },
  remove: async (id) => {
    const result = await request({ type: 'chat.delete', chatId: id })
    if (result.accepted) {
      set((state) => ({
        chats: state.chats.filter((chat) => chat.id !== id),
        current: state.current === id ? null : state.current,
      }))
    }
    void get().refresh()
    return result
  },
  removeAll: async () => {
    const result = await request({ type: 'chat.delete_all' })
    if (result.accepted) set({ chats: [], current: null })
    void get().refresh()
    return result
  },
}))

/** The mission being opened, once the page shows that it is loading. */
export function useLoadingChat(): string | null {
  return useChatsStore((state) => (state.openingLate ? state.opening : null))
}

/** Tells the server a new mission starts: the next run opens a new chat. */
export function startNewChat(): Promise<SendResult> {
  return request({ type: 'chat.new' })
}

/** Renames a saved mission; resolves with the reason when the server declined. */
export function useRenameMission(chat: ChatSummary | undefined) {
  const rename = useChatsStore((state) => state.rename)
  return async (title: string): Promise<string | null> => {
    if (!chat || !title.trim() || title.trim() === chat.title) return null
    const result = await rename(chat.id, title)
    return result.accepted ? null : (result.reason ?? 'Not renamed.')
  }
}

/** The saved title of a chat, if the list has it. */
export function useChatTitle(id: string | undefined): string | undefined {
  return useChatsStore((state) => (id ? state.chats.find((chat) => chat.id === id)?.title : undefined))
}

const REFRESH_DELAY_MS = 300

/**
 * Refreshes the list when a run starts or finishes, so a new mission shows up in the sidebar
 * and its outcome stays current. Returns a function that stops it.
 */
export function startChatSync(isLive: () => boolean): () => void {
  let timer: ReturnType<typeof setTimeout> | undefined
  const schedule = () => {
    clearTimeout(timer)
    timer = setTimeout(() => void useChatsStore.getState().refresh(), REFRESH_DELAY_MS)
  }
  const unsubscribe = useMissionStore.subscribe((state, previous) => {
    if (!isLive()) return
    const { runOrder, runs } = state.mission
    if (runOrder !== previous.mission.runOrder) return schedule()
    const last = runOrder.at(-1)
    if (last && runs[last]?.finished && !previous.mission.runs[last]?.finished) schedule()
  })
  return () => {
    clearTimeout(timer)
    unsubscribe()
  }
}
