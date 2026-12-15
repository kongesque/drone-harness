import { useId } from 'react'
import { RadioGroup } from 'radix-ui'
import { FOCUS_RING } from '@/components/ui/surface'
import { cn } from '@/lib/utils'

const OPTION = cn(
  'h-8 rounded-row px-3 text-xs text-text-secondary transition-colors hover:text-foreground',
  'data-[state=checked]:bg-card data-[state=checked]:text-foreground data-[state=checked]:shadow-sm',
  FOCUS_RING,
)

export function PlannerMode({ thinking, disabled, onChange }: {
  thinking: boolean
  disabled: boolean
  onChange: (thinking: boolean) => void
}) {
  const label = useId()
  const description = useId()
  return (
    <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2">
      <div className="space-y-1">
        <p id={label} className="text-sm">Response mode</p>
        <p id={description} className="text-xs text-muted-foreground">
          Thinking gives the model more time to plan and review.
        </p>
      </div>
      <RadioGroup.Root
        value={thinking ? 'thinking' : 'instant'}
        onValueChange={(value) => onChange(value === 'thinking')}
        disabled={disabled}
        orientation="horizontal"
        aria-labelledby={label}
        aria-describedby={description}
        className="grid shrink-0 grid-cols-2 rounded-row bg-background p-0.5 ring-[0.5px] ring-border data-[disabled]:opacity-60"
      >
        <RadioGroup.Item value="instant" className={OPTION}>Instant</RadioGroup.Item>
        <RadioGroup.Item value="thinking" className={OPTION}>Thinking</RadioGroup.Item>
      </RadioGroup.Root>
    </div>
  )
}
