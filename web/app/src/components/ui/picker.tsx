import { ChevronDown } from 'lucide-react'
import { requestHoldIfPossible } from '@/hooks/useEscapeHold'
import { Button } from './button'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuTrigger,
} from './dropdown-menu'

interface PickerChoice {
  value: string
  label: string
}

/** A row's value as a menu of choices. */
export function Picker({
  label,
  value,
  choices,
  disabled,
  onChange,
}: {
  label: string
  value: string
  choices: readonly PickerChoice[]
  disabled?: boolean
  onChange: (value: string) => void
}) {
  const chosen = choices.find((choice) => choice.value === value)?.label ?? '—'
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button
          variant="secondary"
          aria-label={`${label}: ${chosen}`}
          disabled={disabled}
          className="max-w-full min-w-0 shrink pr-2.5 font-normal tabular-nums"
        >
          <span className="truncate">{chosen}</span>
          <ChevronDown className="text-muted-foreground" aria-hidden />
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent
        align="end"
        collisionPadding={8}
        className="scrollbar-quiet w-auto max-w-80 min-w-36"
        onEscapeKeyDown={(event) => {
          if (requestHoldIfPossible()) event.preventDefault()
        }}
      >
        <DropdownMenuRadioGroup value={value} onValueChange={onChange}>
          {choices.map((choice) => (
            <DropdownMenuRadioItem key={choice.value} value={choice.value}>
              {choice.label}
            </DropdownMenuRadioItem>
          ))}
        </DropdownMenuRadioGroup>
      </DropdownMenuContent>
    </DropdownMenu>
  )
}
