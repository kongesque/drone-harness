import { useEffect } from 'react'
import { setCommandChannel } from '@/commands/channel'
import { createLiveChannel } from '@/commands/live'
import { EvaluationPage } from '@/components/evaluation/EvaluationPage'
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
import { startChatSync, useChatsStore } from '@/store/chats'
import { startFollowingServerSession } from '@/store/droneSwitch'
import { openCurrentRoute, startRouting } from '@/store/navigation'
import { startAutoOpenLiveSession, startCameraSettingSync, useLayoutStore } from '@/store/layout'
import { useHasMission, useLiveStore, useShownChatId } from '@/store/live'
import { useMissionStore } from '@/store/mission'
import { showPage, useEvaluationPage } from '@/store/page'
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
 *
 * The Evaluation page (`/evaluation`) takes the main column like New mission does: no top bar and no
 * live panel.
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
  if (loading) return <ChatLoading />
  return (
    <>
      <RunThread />
      <div className="mx-auto w-full max-w-[760px] shrink-0 px-4 pb-4 sm:px-6">
        {runId && <QuestionCard runId={runId} />}
        <Composer
          mode="steer"
          continueChat={live ? undefined : chatId}
          placeholder={composerPlaceholder(phase, safety, touch, failedLanding)}
          focusWhen={phase === 'finished'}
        />
      </div>
    </>
  )
}

function App() {
  const hasMission = useHasMission()
  const detected = useLiveStore((state) => state.available !== null)
  const opening = useChatsStore((state) => state.opening !== null)
  const evaluation = useEvaluationPage()
  const missionOpen = (hasMission || opening) && !evaluation

  // Go live if a flight server answers; otherwise stay on New mission. Until the answer
  // (a moment on localhost) the page stays empty rather than flashing a replay.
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
        // No flight server: there is nothing saved to open, so `/c/<id>` and `/evaluation` go to New
        // mission, which says the server is not running.
        showPage({ kind: 'missions' })
        useChatsStore.setState({ opening: null })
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
        {/* The sidebar toggle never moves: not between pages, not when the sidebar closes. */}
        <IconButton
          label={rail.open ? 'Collapse sidebar' : 'Expand sidebar'}
          shortcut={shortcutLabel('B')}
          pressed={rail.open}
          onClick={rail.toggle}
          className="absolute top-1.5 left-3 z-50"
        >
          <PanelLeft />
        </IconButton>
        {/* The sidebar runs the full height of the window; the top bar sits beside it, not over it. */}
        <LeftRail />
        <div className="flex min-w-0 flex-1 flex-col">
          {missionOpen && <TopNav />}
          <div className="relative flex min-h-0 flex-1">
            <main className="relative flex min-w-0 flex-1 flex-col">
              {evaluation ? (
                <EvaluationPage />
              ) : missionOpen ? (
                <MissionView loading={opening} />
              ) : detected ? (
                <NewMissionPage />
              ) : null}
            </main>
            {!evaluation && <RightPanel />}
          </div>
        </div>
        <SettingsDialog />
        <SearchDialog />
      </div>
    </TooltipProvider>
  )
}

export default App
