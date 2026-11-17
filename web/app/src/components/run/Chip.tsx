import type { ComponentProps } from 'react'
import { cn } from '@/lib/utils'

export type Tone = 'neutral' | 'ok' | 'warn' | 'danger' | 'safety'

/** Tone only changes the text color. The tag itself stays a quiet grey, never a tinted badge. */
const TONE: Record<Tone, string> = {
  neutral: 'text-text-secondary',
  ok: 'text-ok',
  warn: 'text-warn',
  danger: 'text-danger',
  safety: 'text-safety',
}

/** A small label. Color is never the only carrier of meaning: always include text. */
export function Chip({ tone = 'neutral', className, ...props }: ComponentProps<'span'> & { tone?: Tone }) {
  return (
    <span
      className={cn(
        'inline-flex h-6 items-center gap-1 rounded-inset bg-muted px-2 text-xs whitespace-nowrap',
        TONE[tone],
        className,
      )}
      {...props}
    />
  )
}
