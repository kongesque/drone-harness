import { useState, type ReactNode } from 'react'
import { ChevronDown, Drone, Settings, ShieldCheck, X } from 'lucide-react'
import { DeleteAllMissionsDialog } from '@/components/layout/MissionActions'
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
import { useDroneReading } from '@/hooks/useDroneReading'
import { requestHoldIfPossible } from '@/hooks/useEscapeHold'
import { droneGroups } from '@/lib/droneReading'
import { cn } from '@/lib/utils'
import { useChatsStore } from '@/store/chats'
import { useLayoutStore } from '@/store/layout'
import { useMissionStore } from '@/store/mission'
import { THEME_LABEL, useThemeStore, type ThemePreference } from '@/store/theme'

type Page = 'general' | 'drone' | 'safety'

const PAGES: { id: Page; label: string; icon: typeof Settings }[] = [
  { id: 'general', label: 'General', icon: Settings },
  { id: 'drone', label: 'Drone', icon: Drone },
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

function DeleteAllRow() {
  const none = useChatsStore((state) => state.chats.length === 0)
  const [confirming, setConfirming] = useState(false)
  return (
    <Row label="Delete all missions">
      <Button
        variant="secondary"
        aria-label="Delete all missions"
        className="font-normal text-danger disabled:opacity-50"
        disabled={none}
        onClick={() => setConfirming(true)}
      >
        Delete all
      </Button>
      <DeleteAllMissionsDialog open={confirming} onOpenChange={setConfirming} />
    </Row>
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
        <Row label="Open the live panel when a run starts">
          <Switch checked={autoOpen} onCheckedChange={setAutoOpen} aria-label="Open the live panel when a run starts" />
        </Row>
      </Group>
      <Group label="Missions">
        <DeleteAllRow />
      </Group>
    </>
  )
}

/** What the connected drone is reporting now. It asks only while this page is open. */
function DronePage() {
  const reading = useDroneReading()
  return droneGroups(reading).map((group) => (
    <Group key={group.label} label={group.label} note={group.note}>
      {group.rows.map((row) => (
        <Row key={row.label} label={row.label}>
          <span className={cn(row.warn && 'text-warn')}>{row.value}</span>
        </Row>
      ))}
    </Group>
  ))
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
 * Settings, as a dialog over a dimmed page: pages on the left, the page on the right. Only what
 * this UI can honestly own is here: the theme, one preference, deleting the saved missions, and, read-only,
 * the drone's telemetry and the safety limits, which the backend reports. Esc is still Hold while a drone can be held, so the dialog closes on Esc
 * only when there is nothing to hold; otherwise use the close button or click outside.
 */
export function SettingsDialog() {
  const open = useLayoutStore((state) => state.settingsOpen)
  const setOpen = useLayoutStore((state) => state.setSettingsOpen)
  const [page, setPage] = useState<Page>('general')

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogContent
        aria-describedby={undefined}
        onEscapeKeyDown={(event) => {
          if (requestHoldIfPossible()) event.preventDefault()
        }}
        className={cn(
          DIALOG_SURFACE,
          'flex h-[min(640px,calc(100vh-48px))] w-[min(860px,calc(100vw-24px))] flex-col overflow-hidden bg-background sm:flex-row',
        )}
      >
        <nav aria-label="Settings pages" className="flex shrink-0 gap-0.5 overflow-x-auto border-b-[0.5px] border-border p-3 sm:w-52 sm:flex-col sm:overflow-visible sm:border-r-[0.5px] sm:border-b-0">
          {PAGES.map(({ id, label, icon: Icon }) => (
            <button
              key={id}
              type="button"
              aria-current={page === id ? 'page' : undefined}
              onClick={() => setPage(id)}
              className={cn(
                'flex h-9 w-full items-center gap-3 rounded-row px-3 text-left transition-colors duration-[120ms] ease-out hover:bg-accent focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none',
                page === id && 'bg-accent',
              )}
            >
              <Icon className="size-4 shrink-0" aria-hidden />
              {label}
            </button>
          ))}
        </nav>

        <div className="scrollbar-quiet relative min-w-0 flex-1 overflow-y-auto px-5 py-6 sm:px-8 sm:py-8">
          <DialogTitle className="mb-8 text-lg font-medium">{PAGES.find((p) => p.id === page)?.label}</DialogTitle>
          <div className="space-y-8">
            {page === 'general' ? <General /> : page === 'drone' ? <DronePage /> : <Safety />}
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
