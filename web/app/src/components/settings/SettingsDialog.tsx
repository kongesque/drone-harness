import type { ReactNode } from 'react'
import { ChevronDown, Plug, Settings, ShieldCheck, X } from 'lucide-react'
import { Dialog, DialogClose, DialogContent, DialogTitle } from '@/components/ui/dialog'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import { Button, buttonVariants } from '@/components/ui/button'
import { DIALOG_SURFACE } from '@/components/ui/surface'
import { Switch } from '@/components/ui/switch'
import { requestHoldIfPossible } from '@/hooks/useEscapeHold'
import { cn } from '@/lib/utils'
import { useLayoutStore, type SettingsPage } from '@/store/layout'
import { useMissionStore } from '@/store/mission'
import { THEME_LABEL, useThemeStore, type ThemePreference } from '@/store/theme'
import { ModelProvider } from './ModelProvider'

const PAGES: { id: SettingsPage; label: string; icon: typeof Settings }[] = [
  { id: 'general', label: 'General', icon: Settings },
  { id: 'models', label: 'Models', icon: Plug },
  { id: 'safety', label: 'Safety', icon: ShieldCheck },
]

function Group({ label, note, children }: { label: string; note?: string; children: ReactNode }) {
  return (
    <section className="space-y-2">
      <h3 className="px-1 text-xs text-muted-foreground">{label}</h3>
      <div className="divide-y-[0.5px] divide-border overflow-hidden rounded-dialog bg-card">{children}</div>
      {note && <p className="px-1 text-xs text-muted-foreground">{note}</p>}
    </section>
  )
}

function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex min-h-12 items-center justify-between gap-6 px-4 py-2">
      <span>{label}</span>
      <span className="text-text-secondary tabular-nums">{children}</span>
    </div>
  )
}

function ThemePicker() {
  const preference = useThemeStore((state) => state.preference)
  const setPreference = useThemeStore((state) => state.setPreference)
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button variant="secondary" aria-label="Theme" className="pr-2.5 font-normal">
          {THEME_LABEL[preference]}
          <ChevronDown className="text-muted-foreground" aria-hidden />
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="w-36">
        <DropdownMenuRadioGroup value={preference} onValueChange={(value) => setPreference(value as ThemePreference)}>
          {(Object.keys(THEME_LABEL) as ThemePreference[]).map((id) => (
            <DropdownMenuRadioItem key={id} value={id}>
              {THEME_LABEL[id]}
            </DropdownMenuRadioItem>
          ))}
        </DropdownMenuRadioGroup>
      </DropdownMenuContent>
    </DropdownMenu>
  )
}

function General() {
  const autoOpen = useLayoutStore((state) => state.autoOpenLivePanel)
  const setAutoOpen = useLayoutStore((state) => state.setAutoOpenLivePanel)
  return (
    <>
      <Group label="Appearance">
        <Row label="Theme">
          <ThemePicker />
        </Row>
      </Group>
      <Group label="Interface">
        <Row label="Auto-open the live panel on wide screens">
          <Switch checked={autoOpen} onCheckedChange={setAutoOpen} aria-label="Auto-open the live panel on wide screens" />
        </Row>
      </Group>
    </>
  )
}

function Safety() {
  const limits = useMissionStore((state) => state.mission.session?.limits)
  const mode = useMissionStore((state) => state.mission.session?.mode)
  return (
    <>
      <Group label="Limits" note="Set and enforced by the backend. The UI only shows them.">
        <Row label="Maximum altitude">{limits ? `${limits.maxAltitudeCm} cm` : '—'}</Row>
        <Row label="Minimum battery">{limits ? `${limits.minBatteryPct}%` : '—'}</Row>
      </Group>
      <Group label="Drone">
        <Row label="Mode">{mode ? (mode === 'sim' ? 'Simulation' : 'Real drone') : '—'}</Row>
      </Group>
    </>
  )
}

/**
 * Settings, as a dialog over a dimmed page with navigation on the left. Esc is still Hold
 * while a drone can be held, so the dialog closes on Esc
 * only when there is nothing to hold; otherwise use the close button or click outside.
 */
export function SettingsDialog() {
  const open = useLayoutStore((state) => state.settingsOpen)
  const setOpen = useLayoutStore((state) => state.setSettingsOpen)
  const page = useLayoutStore((state) => state.settingsPage)
  const setPage = useLayoutStore((state) => state.setSettingsPage)

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogContent
        aria-describedby={undefined}
        onEscapeKeyDown={(event) => {
          if (requestHoldIfPossible()) event.preventDefault()
        }}
        className={cn(
          DIALOG_SURFACE,
          'flex h-[min(640px,calc(100dvh-24px))] w-[min(860px,calc(100vw-24px))] flex-col overflow-hidden bg-background sm:h-[min(640px,calc(100dvh-48px))] sm:flex-row',
        )}
      >
        <nav aria-label="Settings pages" className="flex shrink-0 gap-1 overflow-x-auto border-b-[0.5px] border-border p-2.5 sm:w-52 sm:flex-col sm:gap-0.5 sm:overflow-visible sm:border-r-[0.5px] sm:border-b-0 sm:p-3">
          {PAGES.map(({ id, label, icon: Icon }) => (
            <button
              key={id}
              type="button"
              aria-current={page === id ? 'page' : undefined}
              onClick={() => setPage(id)}
              className={cn(
                'flex h-9 flex-1 items-center justify-center gap-2 rounded-row px-3 text-left transition-colors duration-[120ms] ease-out hover:bg-accent focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none sm:w-full sm:flex-none sm:justify-start sm:gap-3',
                page === id && 'bg-accent',
              )}
            >
              <Icon className="size-4 shrink-0" aria-hidden />
              {label}
            </button>
          ))}
        </nav>

        <div className="scrollbar-quiet relative min-w-0 flex-1 overflow-y-auto overscroll-contain px-5 py-6 sm:px-8 sm:py-8">
          <DialogTitle className="mb-6 pr-10 text-lg font-medium sm:mb-8">{PAGES.find((p) => p.id === page)?.label}</DialogTitle>
          <div className="space-y-8">
            {page === 'general' ? <General /> : page === 'models' ? <ModelProvider /> : <Safety />}
          </div>
          <DialogClose
            aria-label="Close settings"
            // A 36 px icon button like the rest: centered on the title's line, its glyph flush with the
            // page's right padding.
            className={cn(buttonVariants({ variant: 'ghost', size: 'icon' }), 'absolute top-5 right-3 sm:top-7 sm:right-6')}
          >
            <X aria-hidden />
          </DialogClose>
        </div>
      </DialogContent>
    </Dialog>
  )
}
