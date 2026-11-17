import { ChevronDown } from 'lucide-react'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import { OUTCOME_LABEL, STRATEGY_LABEL } from '@/lib/labels'
import { missionTitle } from '@/lib/status'
import { useChatTitle } from '@/store/chats'
import { useShownChatId, useVisibleRunIds } from '@/store/live'
import { useMissionStore } from '@/store/mission'

function scrollToRun(runId: string) {
  document.getElementById(`run-${runId}`)?.scrollIntoView({
    behavior: window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth',
    block: 'start',
  })
}

/** The mission's name, with a menu of its runs. Choosing one scrolls the conversation to it. */
export function MissionTitle() {
  const runIds = useVisibleRunIds()
  const saved = useChatTitle(useShownChatId())
  const fallback = useMissionStore((state) => missionTitle(state.mission, runIds[0]))
  const title = saved ?? fallback
  const runs = useMissionStore((state) => state.mission.runs)

  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <button
          type="button"
          className="flex h-9 min-w-0 items-center gap-1.5 rounded-lg px-2.5 font-medium transition-colors duration-[120ms] ease-out hover:bg-accent focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none data-[state=open]:bg-accent"
        >
          <span className="max-w-[9rem] truncate sm:max-w-[18rem]">{title}</span>
          <ChevronDown className="size-4 shrink-0 text-muted-foreground" aria-hidden />
        </button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="start" className="w-72">
        <DropdownMenuLabel className="text-xs text-muted-foreground">Runs in this mission</DropdownMenuLabel>
        <DropdownMenuSeparator />
        {runIds.length === 0 ? (
          <DropdownMenuItem disabled>No runs yet</DropdownMenuItem>
        ) : (
          runIds.map((runId, index) => {
            const run = runs[runId]
            if (!run) return null
            return (
              <DropdownMenuItem key={runId} onSelect={() => scrollToRun(runId)} className="justify-between gap-3">
                <span>
                  Run {index + 1} · {STRATEGY_LABEL[run.strategy]}
                </span>
                <span className="text-xs text-muted-foreground">
                  {run.finished ? OUTCOME_LABEL[run.finished.outcome] : 'in progress'}
                </span>
              </DropdownMenuItem>
            )
          })
        )}
      </DropdownMenuContent>
    </DropdownMenu>
  )
}
