import { sendCommand } from '@/commands/channel'
import type { RequestThinking } from '@/events'
import { visibleRunIds } from '@/lib/status'
import { chatPath, parseRoute } from '@/lib/routes'
import { useChatsStore } from './chats'
import { newMission, openChat, useLiveStore } from './live'
import { useMissionStore } from './mission'
import { usePlayerStore } from './player'

/**
 * The address bar follows the open mission, like a chat app: `/` is New mission and `/c/<id>` is a
 * saved mission. Choosing a mission or New mission changes the address (and Back
 * and Forward work); a new live mission takes its address when the server opens its chat; and
 * loading `/c/<id>` opens that mission.
 */

function push(path: string, replace = false): void {
  if (window.location.pathname === path) return
  if (replace) window.history.replaceState(null, '', path)
  else window.history.pushState(null, '', path)
}

export function goToChat(id: string): Promise<string | null> {
  push(chatPath(id))
  return openAndReport(id)
}

export function goHome(): void {
  push('/')
  newMission()
}

/** Opens a saved mission; if it cannot be opened, says why in the sidebar and goes home. */
async function openAndReport(id: string): Promise<string | null> {
  const reason = await openChat(id)
  useChatsStore.setState({ openError: reason })
  return reason
}

/**
 * Continues an earlier saved mission with a new instruction, like replying in an old chat: the
 * server makes it the current mission again (with its planner conversation) and re-sends its runs,
 * the view switches to the live stream (the same as opening the current mission), and the
 * instruction is sent as the next run. Resolves with the reason when any step is declined.
 */
export async function continueMission(
  id: string,
  instruction: string,
  options?: { model?: { id: string }; thinking?: RequestThinking },
): Promise<string | null> {
  const resumed = await sendCommand({ type: 'chat.resume', chatId: id })
  if (resumed && !resumed.accepted) return resumed.reason ?? 'The mission could not be continued.'
  await useChatsStore.getState().refresh()
  const reason = await openChat(id)
  if (reason) return reason
  const sent = await sendCommand({
    type: 'user.message',
    text: instruction,
    model: options?.model,
    thinking: options?.thinking,
  })
  return sent && !sent.accepted ? (sent.reason ?? 'The request was not sent.') : null
}

/** Opens what the address says. Without a flight server there is nothing saved to open. */
export async function openCurrentRoute(): Promise<void> {
  const route = parseRoute(window.location.pathname)
  if (route.kind === 'chat' && useLiveStore.getState().available) {
    const reason = await openAndReport(route.id)
    if (reason === null) return
    push('/', true)
  } else if (route.kind === 'chat') {
    push('/', true)
  }
  if (useLiveStore.getState().available) newMission()
}

/** The mission on screen when the live session is shown: the first shown run's chat. */
function liveChatId(): string | undefined {
  const live = useLiveStore.getState()
  if (!live.active) return undefined
  const { mission } = useMissionStore.getState()
  const first = visibleRunIds(mission, live.since)[0]
  return first ? mission.runs[first]?.chatId : undefined
}

/**
 * Keeps the address in step with the screen, and answers Back and Forward. Returns a function
 * that stops both.
 */
export function startRouting(): () => void {
  // A live mission that has just opened its chat takes its address, as in a chat app.
  const unsubscribe = useMissionStore.subscribe((state, previous) => {
    if (state.mission.runOrder === previous.mission.runOrder) return
    if (parseRoute(window.location.pathname).kind !== 'home') return
    const id = liveChatId()
    if (id && usePlayerStore.getState().fixture === null) push(chatPath(id), true)
  })
  const onPopState = () => void openCurrentRoute()
  window.addEventListener('popstate', onPopState)
  return () => {
    unsubscribe()
    window.removeEventListener('popstate', onPopState)
  }
}
