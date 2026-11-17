import { ChevronDown } from 'lucide-react'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import { FOCUS_RING, HOVER_TRANSITION } from '@/components/ui/surface'
import { MODELS, modelLabel } from '@/lib/models'
import { cn } from '@/lib/utils'

/** "Model ⌄": which model plans the run. */
export function ModelPicker({ value, onChange }: { value: string; onChange: (id: string) => void }) {
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <button
          type="button"
          aria-label="Model"
          className={cn(
            'flex h-8 items-center gap-1 rounded-full pr-2.5 pl-3 text-text-secondary hover:bg-accent hover:text-foreground data-[state=open]:bg-accent data-[state=open]:text-foreground',
            HOVER_TRANSITION,
            FOCUS_RING,
          )}
        >
          {modelLabel(value)}
          <ChevronDown className="size-4" aria-hidden />
        </button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" side="top" className="w-44">
        <DropdownMenuRadioGroup value={value} onValueChange={onChange}>
          {MODELS.map((model) => (
            <DropdownMenuRadioItem key={model.id} value={model.id}>
              {model.label}
            </DropdownMenuRadioItem>
          ))}
        </DropdownMenuRadioGroup>
      </DropdownMenuContent>
    </DropdownMenu>
  )
}
