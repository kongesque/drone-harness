import { useState, type ReactNode } from 'react'
import { FlightModeSwitch } from '@/components/mission/FlightModeSwitch'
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
import { useLimits } from '@/hooks/useLimits'
import type { SafetyLimits } from '@/events/types'
import { droneConnection, droneGroups } from '@/lib/droneReading'
import { cn } from '@/lib/utils'
import { useChatsStore } from '@/store/chats'
import { useDroneSwitchStore } from '@/store/droneSwitch'
import { useLayoutStore } from '@/store/layout'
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

/** A row's value as a menu of choices. */
function Picker({
  label,
  value,
  choices,
  disabled,
  onChange,
}: {
  label: string
  value: string
  choices: { value: string; label: string }[]
  disabled?: boolean
  onChange: (value: string) => void
}) {
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button variant="secondary" aria-label={label} disabled={disabled} className="pr-2.5 font-normal tabular-nums">
          {choices.find((choice) => choice.value === value)?.label ?? '—'}
          <ChevronDown className="text-muted-foreground" aria-hidden />
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent
        align="end"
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

function ThemePicker() {
  const preference = useThemeStore((state) => state.preference)
  const setPreference = useThemeStore((state) => state.setPreference)
  return (
    <Picker
      label="Theme"
      value={preference}
      choices={(Object.keys(THEME_LABEL) as ThemePreference[]).map((id) => ({ value: id, label: THEME_LABEL[id] }))}
      onChange={(value) => setPreference(value as ThemePreference)}
    />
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

/**
 * Which one is flown, whether it is there, and what it is reporting now. It asks only while this
 * page is open.
 */
function DronePage() {
  const reading = useDroneReading()
  const wanted = useLayoutStore((state) => state.flightMode)
  const connecting = useDroneSwitchStore((state) => state.connecting)
  const problem = useDroneSwitchStore((state) => state.problem)
  const connection = droneConnection(wanted, reading, connecting, problem)
  return (
    <>
      <Group label="Connection" note={connection.note}>
        <Row label="Fly">
          <FlightModeSwitch />
        </Row>
        <Row label="Status">
          <span role="status" className={cn(connection.warn && 'text-warn')}>
            {connection.status}
          </span>
        </Row>
      </Group>
      {connection.live &&
        reading &&
        droneGroups(reading).map((group) => (
          <Group key={group.label} label={group.label}>
            {group.rows.map((row) => (
              <Row key={row.label} label={row.label}>
                {row.value}
              </Row>
            ))}
          </Group>
        ))}
    </>
  )
}

/** Each limit and the values offered for it, all inside the server's ranges. */
const LIMITS: { key: keyof SafetyLimits; label: string; values: number[]; unit: string }[] = [
  { key: 'maxAltitudeCm', label: 'Maximum altitude', values: [100, 150, 200, 250, 300, 400, 500, 650], unit: ' cm' },
  { key: 'maxRadiusCm', label: 'Maximum distance from takeoff', values: [100, 200, 300, 500, 700, 1000], unit: ' cm' },
  { key: 'minBatteryPct', label: 'Minimum battery for takeoff', values: [10, 20, 30, 40, 50], unit: '%' },
]

function Safety() {
  const { limits, problem, change } = useLimits()
  return (
    <div className="space-y-2">
      <Group
        label="Flight limits"
        note="Every plan is checked against these before it flies, on the drone and in the simulator. Clear at least that much room."
      >
        {LIMITS.map(({ key, label, values, unit }) => {
          const current = limits?.[key]
          // A value set on the command line may not be one of the offered ones.
          const offered = current === undefined || values.includes(current) ? values : [...values, current].sort((a, b) => a - b)
          return (
            <Row key={key} label={label}>
              <Picker
                label={label}
                value={String(current)}
                choices={current === undefined ? [] : offered.map((n) => ({ value: String(n), label: `${n}${unit}` }))}
                disabled={current === undefined}
                onChange={(value) => void change({ [key]: Number(value) })}
              />
            </Row>
          )
        })}
      </Group>
      {problem && (
        <p role="status" className="px-1 text-xs text-warn">
          {problem}
        </p>
      )}
    </div>
  )
}

/**
 * Settings, as a dialog over a dimmed page: pages on the left, the page on the right. The theme,
 * one preference and deleting the saved missions; which drone is flown, with its telemetry; and the
 * flight limits, which the backend holds and enforces. Esc is still Hold while a run is going, so the
 * dialog closes on Esc only when there is nothing to hold; otherwise use the close button or click
 * outside.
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
