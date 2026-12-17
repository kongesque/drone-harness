import { Check, ChevronDown } from 'lucide-react'
import { cn } from '@/lib/utils'
import { MODELS, modelName } from '@/lib/models'
import { useLayoutStore } from '@/store/layout'
import { useMissionStore } from '@/store/mission'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'

/**
 * The model that planned the run, as the flight server reports it (`session.started`). A run keeps
 * the model it started with, so in the run box this is a label, not a choice. Nothing shows when
 * there is no server or no LLM.
 */
export function ModelLabel() {
  const model = useMissionStore((state) => state.mission.session?.model?.id)
  if (!model) return null
  return (
    <span
      title="The model that planned this run."
      className="flex h-8 items-center px-3 text-text-secondary select-none"
    >
      {modelName(model)}
    </span>
  )
}

/**
 * The model for the next run, in the start box. Only a control for now: the choice stays in the UI
 * and the flight server plans with the model it was started with. The model that is not connected
 * is listed and says so. Nothing shows when there is no server or no LLM.
 */
export function ModelPicker() {
  const available = useMissionStore((state) => state.mission.session?.model !== undefined)
  const model = useLayoutStore((state) => state.model)
  const setModel = useLayoutStore((state) => state.setModel)
  if (!available) return null
  return (
    <DropdownMenu>
      <DropdownMenuTrigger
        aria-label={`Model: ${model}`}
        className="group flex h-8 items-center gap-1 rounded-full pr-2 pl-3 text-text-secondary transition-colors duration-[120ms] ease-out outline-none hover:bg-accent hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring data-[state=open]:bg-accent data-[state=open]:text-foreground"
      >
        {model}
        <ChevronDown className="size-3.5 transition-transform duration-200 ease-soft group-data-[state=open]:rotate-180" aria-hidden />
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="w-auto min-w-56">
        {MODELS.map((option) => (
          <DropdownMenuItem key={option.id} onSelect={() => setModel(option.id)} className="justify-between gap-6">
            <span className="flex items-baseline gap-2">
              {option.id}
              {!option.serverId && <span className="text-xs text-muted-foreground">Not connected</span>}
            </span>
            <Check className={cn('size-4', option.id !== model && 'invisible')} aria-hidden />
          </DropdownMenuItem>
        ))}
      </DropdownMenuContent>
    </DropdownMenu>
  )
}
