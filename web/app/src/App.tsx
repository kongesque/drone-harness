import { useEffect, useLayoutEffect } from 'react'
import { setCommandChannel } from '@/commands/channel'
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
import { RunThread } from '@/components/run/RunThread'
import { TooltipProvider } from '@/components/ui/tooltip'
import { useEscapeHold } from '@/hooks/useEscapeHold'
import { useLayoutShortcuts } from '@/hooks/useLayoutShortcuts'
import { useRail } from '@/hooks/useRail'
import { composerPlaceholder } from '@/lib/composerHint'
import { shortcutLabel } from '@/lib/shortcuts'
import { FIXTURE_NAMES } from '@/sources/fixtures'
import { PanelLeft } from 'lucide-react'
import { startAutoOpenLiveSession } from '@/store/layout'
import { useMissionStore } from '@/store/mission'
import { usePlayerStore } from '@/store/player'
import { startSafetyWatcher } from '@/store/safety'
import { startThemeSync } from '@/store/theme'

/**
 * App shell. With a mission open: a top bar over three columns (left rail, conversation, live
 * session panel), where the conversation is the Run view fed by the fixture player (the replay
 * bar is a dev harness). With no mission open it is the New mission page: just the left rail
 * and the page, no top bar and no live panel. Search and Settings are still visual placeholders.
 */

const DEFAULT_FIXTURE = 'partial-rotation.llm-replan'

/** A thin amber line across the top in REAL mode, so the two modes can never be confused. */
function RealModeEdge() {
  const real = useMissionStore((state) => state.mission.session?.mode === 'real')
  return real ? <div className="absolute inset-x-0 top-0 z-30 h-0.5 bg-warn" aria-hidden /> : null
}

/** The open mission: replay bar, the run thread, and a box to steer it. All share one column. */
function MissionView() {
  const phase = useMissionStore((state) => {
    const id = state.mission.runOrder.at(-1)
    return id ? state.mission.runs[id]?.phase : undefined
  })
  return (
    <>
      <div className="mx-auto w-full max-w-[760px] shrink-0 px-4 pt-3 sm:px-6">
        <PlayerBar />
      </div>
      <RunThread />
      <div className="mx-auto w-full max-w-[760px] shrink-0 px-4 pb-4 sm:px-6">
        <Composer mode="steer" placeholder={composerPlaceholder(phase)} focusWhen={phase === 'finished'} />
      </div>
    </>
  )
}

function App() {
  const hasMission = usePlayerStore((state) => state.fixture !== null)

  // Open the default recording before the first paint, so the app does not flash the empty page.
  // Safe under StrictMode: loading is idempotent.
  useLayoutEffect(() => {
    const { fixture, load } = usePlayerStore.getState()
    if (fixture === null && FIXTURE_NAMES.length > 0) {
      load(FIXTURE_NAMES.includes(DEFAULT_FIXTURE) ? DEFAULT_FIXTURE : FIXTURE_NAMES[0])
    }
  }, [])

  // Open the live session panel whenever a run starts.
  useEffect(() => startAutoOpenLiveSession(), [])

  // Esc means Hold, from anywhere.
  useEscapeHold()
  useLayoutShortcuts()
  const rail = useRail()

  // With no mission open, the (simulated) backend runs pre-flight. Read the store, not the render:
  // on first load the default recording is opened just before this effect runs.
  useEffect(() => {
    if (usePlayerStore.getState().fixture !== null) return
    return startReplayPreflight()
  }, [hasMission])

  // Requests go to the replay stand-in until a live connection exists.
  useEffect(() => setCommandChannel(createReplayEcho()), [])
  useEffect(() => startSafetyWatcher(), [])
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
          {hasMission && <TopNav />}
          <div className="relative flex min-h-0 flex-1">
            <main className="relative flex min-w-0 flex-1 flex-col">
              {hasMission ? <MissionView /> : <NewMissionPage />}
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
