import { cn } from '@/lib/utils'
import { HOVER_TRANSITION } from '@/components/ui/surface'

/** A row that opens something: a run, or its own details. */
export const ROW = cn(
  'group flex min-h-14 w-full items-center gap-3 px-4 py-3 text-left hover:bg-accent focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring focus-visible:outline-none',
  HOVER_TRANSITION,
)
