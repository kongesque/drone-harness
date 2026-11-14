import { Pause, Play } from 'lucide-react'
import { usePlayerStore } from '@/store/player'

/**
 * Replay controls for a recorded run: play or pause, scrub, and speed. It is also the control for
 * the "replay a recorded flight" fallback in the demo. Choosing which recording to play is the
 * left rail's job. Kept quiet: a 36 px strip the width of the conversation column, no border.
 * Pressing play at the end starts the run again, so there is no separate restart button.
 */

const SPEEDS = [1, 2, 4, 8]
const seconds = (ms: number) => (ms / 1000).toFixed(1)

export function PlayerBar() {
  const status = usePlayerStore((s) => s.status)
  const speed = usePlayerStore((s) => s.speed)
  const position = usePlayerStore((s) => s.position)
  const duration = usePlayerStore((s) => s.duration)
  const toggle = usePlayerStore((s) => s.toggle)
  const seek = usePlayerStore((s) => s.seek)
  const setSpeed = usePlayerStore((s) => s.setSpeed)

  const idle = status === 'idle'
  const playing = status === 'playing'
  const nextSpeed = SPEEDS[(SPEEDS.indexOf(speed) + 1) % SPEEDS.length]

  return (
    <div className="flex h-9 items-center gap-2 rounded-row bg-muted px-1.5 text-xs">
      <button
        type="button"
        onClick={toggle}
        disabled={idle}
        aria-label={playing ? 'Pause replay' : 'Play replay'}
        className="grid size-7 shrink-0 place-items-center rounded-full text-text-secondary transition-colors duration-[120ms] ease-out hover:bg-accent hover:text-foreground disabled:pointer-events-none disabled:opacity-40"
      >
        {playing ? <Pause className="size-4" aria-hidden /> : <Play className="size-4" aria-hidden />}
      </button>

      <input
        type="range"
        aria-label="Replay position"
        className="min-w-0 flex-1 accent-primary"
        min={0}
        max={duration}
        step={50}
        value={position}
        disabled={idle}
        onChange={(event) => seek(Number(event.target.value))}
      />

      <span className="w-24 shrink-0 text-right whitespace-nowrap tabular-nums text-muted-foreground">
        {seconds(position)} / {seconds(duration)} s
      </span>

      <button
        type="button"
        onClick={() => setSpeed(nextSpeed)}
        disabled={idle}
        aria-label={`Replay speed ${speed}×. Change to ${nextSpeed}×`}
        className="h-7 w-9 shrink-0 rounded-full tabular-nums text-text-secondary transition-colors duration-[120ms] ease-out hover:bg-accent hover:text-foreground disabled:pointer-events-none disabled:opacity-40"
      >
        {speed}×
      </button>
    </div>
  )
}
