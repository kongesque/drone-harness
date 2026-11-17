import { useEffect } from 'react'
import { setCommandChannel } from '@/commands/channel'
import { createLiveChannel } from '@/commands/live'
import { createReplayEcho } from '@/commands/replayEcho'
import { startReplayPreflight } from '@/commands/replayPreflight'
import { Composer } from '@/components/composer/Composer'
import { PlayerBar } from '@/components/dev/PlayerBar'
import { IconButton } from '@/components/layout/IconButton'
import { LeftRail } from '@/components/layout/LeftRail'
import { RightPanel } from '@/components/layout/RightPanel'
import { TopNav } from '@/components/layout/TopNav'
import { NewMissionPage } from '@/components/mission/NewMissionPage'
import { SearchDialog } from '@/components/search/SearchDialog'
import { SettingsDialog } from '@/components/settings/SettingsDialog'
import { ChatSkeleton, ComposerSkeleton } from '@/components/run/ChatSkeleton'
import { RunThread } from '@/components/run/RunThread'
import { TooltipProvider } from '@/components/ui/tooltip'
import { useEscapeHold } from '@/hooks/useEscapeHold'
import { useLayoutShortcuts } from '@/hooks/useLayoutShortcuts'
import { useRail } from '@/hooks/useRail'
import { composerPlaceholder } from '@/lib/composerHint'
import { shortcutLabel } from '@/lib/shortcuts'
import { FIXTURE_NAMES } from '@/sources/fixtures'
import { PanelLeft } from 'lucide-react'
import { startChatSync, useChatsStore } from '@/store/chats'
import { openCurrentRoute, startRouting } from '@/store/navigation'
import { startAutoOpenLiveSession } from '@/store/layout'
import { useHasMission, useLiveStore } from '@/store/live'
import { useMissionStore } from '@/store/mission'
import { usePlayerStore } from '@/store/player'
import { startSafetyWatcher } from '@/store/safety'
import { startThemeSync } from '@/store/theme'

/**
 * App shell. With a mission open: a top bar over three columns (left rail, conversation, live
 * session panel), where the conversation is the Run view fed by the live flight server or by the
 * fixture player (the replay bar is a dev harness). With no mission open it is the New mission
 * page: just the left rail and the page, no top bar and no live panel. Search and Settings are
 * still visual placeholders.
 *
 * On start the app looks for a flight server (server/, proxied by Vite). If one answers, the UI
 * goes live; otherwise it opens the default recording, as before.
 */

const DEFAULT_FIXTURE = 'partial-rotation.llm-replan'

/** A thin amber line across the top in REAL mode, so the two modes can never be confused. */
function RealModeEdge() {
  const real = useMissionStore((state) => state.mission.session?.mode === 'real')
  return real ? <div className="absolute inset-x-0 top-0 z-30 h-0.5 bg-warn" aria-hidden /> : null
}

/** The open mission: replay bar, the run thread, and a box to steer it. All share one column. */
function MissionView({ loading }: { loading: boolean }) {
  const phase = useMissionStore((state) => {
    const id = state.mission.runOrder.at(-1)
    return id ? state.mission.runs[id]?.phase : undefined
  })
  const live = useLiveStore((state) => state.active)
  // While a saved mission loads, skeletons stand in for the thread and the box.
  if (loading) {
    return (
      <>
        <div className="scrollbar-quiet min-h-0 flex-1 overflow-y-auto [scrollbar-gutter:stable_both-edges]">
          <div className="mx-auto w-full max-w-[760px] px-4 pt-4 pb-8 sm:px-6">
            <ChatSkeleton />
          </div>
        </div>
        <div className="mx-auto w-full max-w-[760px] shrink-0 px-4 pb-4 sm:px-6">
          <ComposerSkeleton />
        </div>
      </>
    )
  }
  return (
    <>
      {!live && (
        <div className="mx-auto w-full max-w-[760px] shrink-0 px-4 pt-3 sm:px-6">
          <PlayerBar />
        </div>
      )}
      <RunThread />
      <div className="mx-auto w-full max-w-[760px] shrink-0 px-4 pb-4 sm:px-6">
        <Composer mode="steer" placeholder={composerPlaceholder(phase)} focusWhen={phase === 'finished'} />
      </div>
    </>
  )
}

function App() {
  const hasMission = useHasMission()
  const live = useLiveStore((state) => state.active)
  const detected = useLiveStore((state) => state.available !== null)
  const opening = useChatsStore((state) => state.opening !== null)

  // Go live if a flight server answers; otherwise open the default recording. Until the answer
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
        // No flight server: there is nothing saved to open, so `/c/<id>` falls back to the replay.
        useChatsStore.setState({ opening: null })
        if (window.location.pathname !== '/') window.history.replaceState(null, '', '/')
        const { fixture, load } = usePlayerStore.getState()
        if (fixture === null && FIXTURE_NAMES.length > 0) {
          load(FIXTURE_NAMES.includes(DEFAULT_FIXTURE) ? DEFAULT_FIXTURE : FIXTURE_NAMES[0])
        }
      })
    return () => {
      cancelled = true
    }
  }, [])

  // Open the live session panel whenever a run starts.
  useEffect(() => startAutoOpenLiveSession(), [])

  // Esc means Hold, from anywhere.
  useEscapeHold()
  useLayoutShortcuts()
  const rail = useRail()

  // In replay, with no mission open, the stand-in backend runs pre-flight. Live, the server does.
  useEffect(() => {
    if (!detected || live || usePlayerStore.getState().fixture !== null) return
    return startReplayPreflight()
  }, [hasMission, detected, live])

  // Requests go to the flight server when live, and to the replay stand-in otherwise.
  useEffect(() => setCommandChannel(live ? createLiveChannel() : createReplayEcho()), [live])
  useEffect(() => startSafetyWatcher(), [])
  // The address bar follows the open mission, and Back and Forward move between missions.
  useEffect(() => startRouting(), [])
  // Saved missions in the sidebar follow the live runs.
  useEffect(() => startChatSync(() => useLiveStore.getState().active), [])
  useEffect(() => startThemeSync(), [])

  return (
    <TooltipProvider delayDuration={300}>
      <div className="relative flex h-full">
        <RealModeEdge />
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
          {(hasMission || opening) && <TopNav />}
          <div className="relative flex min-h-0 flex-1">
            <main className="relative flex min-w-0 flex-1 flex-col">
              {hasMission || opening ? <MissionView loading={opening} /> : detected ? <NewMissionPage /> : null}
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
