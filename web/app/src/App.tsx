import { useEffect } from 'react'
import { setCommandChannel } from '@/commands/channel'
import { createLiveChannel } from '@/commands/live'
import { Composer } from '@/components/composer/Composer'
import { IconButton } from '@/components/layout/IconButton'
import { LeftRail } from '@/components/layout/LeftRail'
import { RightPanel } from '@/components/layout/RightPanel'
import { TopNav } from '@/components/layout/TopNav'
import { NewMissionPage } from '@/components/mission/NewMissionPage'
import { SearchDialog } from '@/components/search/SearchDialog'
import { SettingsDialog } from '@/components/settings/SettingsDialog'
import { ChatLoading } from '@/components/run/ChatLoading'
import { QuestionCard } from '@/components/run/QuestionCard'
import { RunThread } from '@/components/run/RunThread'
import { TooltipProvider } from '@/components/ui/tooltip'
import { useEscapeHold } from '@/hooks/useEscapeHold'
import { useAutoFlightMode } from '@/hooks/useAutoFlightMode'
import { useKeepConnecting } from '@/hooks/useKeepConnecting'
import { useLayoutShortcuts } from '@/hooks/useLayoutShortcuts'
import { useRail } from '@/hooks/useRail'
import { composerPlaceholder } from '@/lib/composerHint'
import { landingFailed } from '@/lib/safety'
import { shortcutLabel } from '@/lib/shortcuts'
import { useTouch } from '@/lib/viewport'
import { PanelLeft } from 'lucide-react'
import { startChatSync, useChatsStore, useLoadingChat } from '@/store/chats'
import { startFollowingServerSession } from '@/store/droneSwitch'
import { openCurrentRoute, startRouting } from '@/store/navigation'
import { startAutoOpenLiveSession, startCameraSettingSync, useLayoutStore } from '@/store/layout'
import { useHasMission, useLiveStore, useShownChatId } from '@/store/live'
import { useMissionStore } from '@/store/mission'
import { startSafetyWatcher } from '@/store/safety'
import { startThemeSync } from '@/store/theme'

/**
 * App shell. With a mission open: a top bar over three columns (left rail, conversation, live
 * session panel), where the conversation is the Run view fed by the live flight server, or a saved
 * mission shown as it finished. With no mission open it is the New mission page: just the left
 * rail and the page, no top bar and no live panel.
 *
 * On start the app looks for a flight server (server/, proxied by Vite). If one answers, the UI
 * goes live; otherwise it stays on New mission, which says the server is not running.
 */

/** The open mission: the run thread and the message box. Both share one column. */
function MissionView({ loading }: { loading: boolean }) {
  const runId = useMissionStore((state) => state.mission.runOrder.at(-1))
  const phase = useMissionStore((state) => (runId ? state.mission.runs[runId]?.phase : undefined))
  // Not following the live stream means an earlier mission, shown as it was saved; an
  // instruction there continues it.
  const live = useLiveStore((state) => state.active)
  const chatId = useShownChatId()
  const safety = useMissionStore((state) => state.mission.safety.state)
  const failedLanding = useMissionStore((state) => landingFailed(state.mission.safety.state, state.mission.safety.source))
  const touch = useTouch()
  const threadKey = useChatsStore((state) => state.shown)
  if (loading) return <ChatLoading />
  return (
    <>
      <RunThread key={threadKey} />
      {/* The thread's scrollbar gutter (10 px a side) is kept free here too, so both have the same edges. */}
      <div className="shrink-0 sm:pointer-fine:px-2.5">
        <div className="mx-auto w-full max-w-[760px] px-4 pb-4 sm:px-6">
          {runId && <QuestionCard runId={runId} />}
          <Composer
            mode="steer"
            continueChat={live ? undefined : chatId}
            placeholder={composerPlaceholder(phase, safety, touch, failedLanding)}
            focusWhen={phase === 'finished'}
          />
        </div>
      </div>
    </>
  )
}

function App() {
  const hasMission = useHasMission()
  const detected = useLiveStore((state) => state.available !== null)
  const opening = useChatsStore((state) => state.opening)
  const shown = useShownChatId()
  const loading = useLoadingChat() !== null
  const opened = useChatsStore((state) => state.opened)
  const missionOpen = hasMission || loading

  // Go live if a flight server answers; otherwise stay on New mission. Until the answer
  // (a moment on localhost) the page stays empty rather than flashing New mission.
  // Safe under StrictMode: both paths are idempotent.
  useEffect(() => {
    let cancelled = false
    void useLiveStore
      .getState()
      .detect()
      .then((available) => {
        if (cancelled) return
        if (available) {
          // The address says which mission to open: `/c/<id>`, or New mission for `/`.
          void useChatsStore
            .getState()
            .refresh()
            .then(() => openCurrentRoute())
          return
        }
        // No flight server: there is nothing saved to open, so `/c/<id>` goes to New mission, which
        // says the server is not running.
        useChatsStore.setState({ opening: null, openingLate: false })
        useLayoutStore.getState().setRightOpen(false)
        if (window.location.pathname !== '/') window.history.replaceState(null, '', '/')
      })
    return () => {
      cancelled = true
    }
  }, [])

  // Open the live session panel whenever a run starts.
  useEffect(() => startAutoOpenLiveSession(), [])

  // Esc means Hold, from anywhere.
  useEscapeHold()
  useKeepConnecting()
  useAutoFlightMode()
  useLayoutShortcuts()
  const rail = useRail()

  // Requests go to the flight server whenever one answered, whichever mission is on screen: a
  // stop request must reach it even while an earlier mission is open. Without a server they are
  // declined, with the reason.
  const available = useLiveStore((state) => state.available === true)
  useEffect(() => (available ? setCommandChannel(createLiveChannel()) : undefined), [available])
  useEffect(() => startSafetyWatcher(), [])
  // The Drone | Simulator switch shows what the server flies.
  useEffect(() => startFollowingServerSession(), [])
  // The address bar follows the open mission, and Back and Forward move between missions.
  useEffect(() => startRouting(), [])
  // Saved missions in the sidebar follow the live runs.
  useEffect(() => startChatSync(() => useLiveStore.getState().active), [])
  useEffect(() => startThemeSync(), [])
  useEffect(() => startCameraSettingSync(), [])

  return (
    <TooltipProvider delayDuration={300}>
      <div className="relative flex h-full">
        {/* The sidebar toggle never moves: not between pages, not when the sidebar closes. Its icon is
            centered on the column of icons below it (New mission, Settings). */}
        <IconButton
          label={rail.open ? 'Collapse sidebar' : 'Expand sidebar'}
          shortcut={shortcutLabel('B')}
          pressed={rail.open}
          onClick={rail.toggle}
          className="absolute top-1.5 left-3.5 z-50"
        >
          <PanelLeft />
        </IconButton>
        {/* The sidebar runs the full height of the window; the top bar sits beside it, not over it. */}
        <LeftRail />
        <div className="flex min-w-0 flex-1 flex-col">
          {missionOpen && <TopNav />}
          <div className="relative flex min-h-0 flex-1">
            {/* What is still here while another mission opens is about to go: it takes no more input. */}
            <main inert={opening !== null && opening !== shown && !loading} className="relative flex min-w-0 flex-1 flex-col">
              {missionOpen ? (
                <MissionView key={opened} loading={loading} />
              ) : detected ? (
                <NewMissionPage />
              ) : null}
            </main>
            <RightPanel />
          </div>
        </div>
        <SettingsDialog />
        <SearchDialog />
      </div>
    </TooltipProvider>
  )
}

export default App
