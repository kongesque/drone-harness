import { sendCommand } from '@/commands/channel'
import { visibleRunIds } from '@/lib/status'
import { benchmarkPath, chatPath, parseRoute } from '@/lib/routes'
import { useChatsStore } from './chats'
import { modelChoice } from './layout'
import { newMission, openChat, useLiveStore } from './live'
import { useMissionStore } from './mission'
import { showPage } from './page'
import { usePlayerStore } from './player'

/**
 * The address bar follows the open page, like a chat app: `/` is New mission, `/c/<id>` is a
 * saved mission and `/benchmark` the Benchmark page. Choosing a mission or New mission changes
 * the address (and Back and Forward work); a new live mission takes its address when the server
 * opens its chat; and loading `/c/<id>` opens that mission.
 */

function push(path: string, replace = false): void {
  if (window.location.pathname === path) return
  if (replace) window.history.replaceState(null, '', path)
  else window.history.pushState(null, '', path)
}

export function goToChat(id: string): Promise<string | null> {
  push(chatPath(id))
  showPage({ kind: 'missions' })
  return openAndReport(id)
}

export function goHome(): void {
  push('/')
  showPage({ kind: 'missions' })
  newMission()
}

/** The Benchmark page: the list of runs, or one run. */
export function goToBenchmark(id: string | null = null): void {
  push(benchmarkPath(id))
  showPage({ kind: 'benchmark', id })
}

/**
 * Watches the baseline's current flight: the live stream, with every run of the session shown.
 * Each episode is a new session, so the view moves on to the next one by itself.
 */
export function watchLive(): void {
  push('/')
  showPage({ kind: 'missions' })
  const live = useLiveStore.getState()
  if (live.active) useLiveStore.setState({ since: 0 })
  else live.connect()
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
 * the instruction is sent as the next run, and the view switches to the live stream (the same as
 * opening the current mission). Resolves with the reason when any step is declined; the view
 * switches last, so the message box is still there to show it, with the text you typed.
 */
export async function continueMission(id: string, instruction: string): Promise<string | null> {
  const resumed = await sendCommand({ type: 'chat.resume', chatId: id })
  if (resumed && !resumed.accepted) return resumed.reason ?? 'The mission could not be continued.'
  const sent = await sendCommand({ type: 'user.message', text: instruction, ...modelChoice() })
  if (sent && !sent.accepted) return sent.reason ?? 'The request was not sent.'
  await useChatsStore.getState().refresh()
  return openChat(id)
}

/**
 * Opens what the address says. Without a flight server there is nothing saved to open, and the
 * Benchmark page opens only on a benchmark server.
 */
export async function openCurrentRoute(): Promise<void> {
  const route = parseRoute(window.location.pathname)
  if (route.kind === 'benchmark' && useLiveStore.getState().available && useChatsStore.getState().benchmark) {
    showPage(route)
    return
  }
  showPage({ kind: 'missions' })
  if (route.kind === 'benchmark') push('/', true)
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
