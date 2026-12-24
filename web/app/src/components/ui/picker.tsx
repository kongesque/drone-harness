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
          variant="ghost"
          aria-label={`${label}: ${chosen}`}
          disabled={disabled}
          // Its arrow is flush with the switches in the rows around it; the fill shows on hover.
          className="-mr-2.5 max-w-[calc(100%+0.625rem)] min-w-0 shrink pr-2.5 font-normal tabular-nums"
        >
          <span className="truncate">{chosen}</span>
          <ChevronDown className="text-muted-foreground" aria-hidden />
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent
        align="end"
        collisionPadding={8}
        className="w-36"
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
