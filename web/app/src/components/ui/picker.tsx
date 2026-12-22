import { Fragment } from 'react'
import { ChevronDown } from 'lucide-react'
import { requestHoldIfPossible } from '@/hooks/useEscapeHold'
import { cn } from '@/lib/utils'
import { Button } from './button'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuLabel,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuTrigger,
} from './dropdown-menu'

export interface PickerChoice {
  value: string
  label: string
  /** The small label over the choices it belongs with; they follow each other in the list. */
  group?: string
  /** Shown, but cannot be chosen; `note` says why. */
  disabled?: boolean
  note?: string
}

/** A row's value as a menu of choices. */
export function Picker({
  label,
  value,
  choices,
  disabled,
  onChange,
  onOpenChange,
  className,
}: {
  label: string
  value: string
  choices: readonly PickerChoice[]
  disabled?: boolean
  onChange: (value: string) => void
  onOpenChange?: (open: boolean) => void
  /** The menu's width. */
  className?: string
}) {
  const chosen = choices.find((choice) => choice.value === value)?.label ?? '—'
  return (
    <DropdownMenu onOpenChange={onOpenChange}>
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
        className={cn('w-36', className)}
        onEscapeKeyDown={(event) => {
          if (requestHoldIfPossible()) event.preventDefault()
        }}
      >
        <DropdownMenuRadioGroup value={value} onValueChange={onChange}>
          {choices.map((choice, index) => (
            <Fragment key={choice.value}>
              {choice.group && choice.group !== choices[index - 1]?.group && <DropdownMenuLabel>{choice.group}</DropdownMenuLabel>}
              <DropdownMenuRadioItem value={choice.value} disabled={choice.disabled} className="flex-wrap gap-x-3 gap-y-0">
                <span>{choice.label}</span>
                {choice.note && <span className="ml-auto text-xs text-muted-foreground">{choice.note}</span>}
              </DropdownMenuRadioItem>
            </Fragment>
          ))}
        </DropdownMenuRadioGroup>
      </DropdownMenuContent>
    </DropdownMenu>
  )
}
