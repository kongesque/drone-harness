import { useState, type ReactNode } from 'react'
import { sendCommand } from '@/commands/channel'
import { FlightModeSwitch } from '@/components/mission/FlightModeSwitch'
import { ChevronDown, Drone, Settings, ShieldCheck, X, type LucideIcon } from 'lucide-react'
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
import { useReason } from '@/hooks/useReason'
import type { SafetyLimits } from '@/events/types'
import { droneConnection, droneGroups } from '@/lib/droneReading'
import { cn } from '@/lib/utils'
import { useChatsStore } from '@/store/chats'
import { useDroneSwitchStore } from '@/store/droneSwitch'
import { useLayoutStore, type SettingsPage } from '@/store/layout'
import { THEME_LABEL, useThemeStore, type ThemePreference } from '@/store/theme'

const PAGES: { id: SettingsPage; label: string; icon: LucideIcon }[] = [
  { id: 'general', label: 'General', icon: Settings },
  { id: 'drone', label: 'Drone', icon: Drone },
  { id: 'safety', label: 'Safety', icon: ShieldCheck },
]

function Group({ label, note, children }: { label: string; note?: ReactNode; children: ReactNode }) {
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
  const showLiveCamera = useLayoutStore((state) => state.showLiveCamera)
  const setShowLiveCamera = useLayoutStore((state) => state.setShowLiveCamera)
  return (
    <>
      <Group label="Display" note="Mission pads may read more reliably with the live camera off.">
        <Row label="Theme">
          <ThemePicker />
        </Row>
        <Row label="Show live camera">
          <Switch checked={showLiveCamera} onCheckedChange={setShowLiveCamera} aria-label="Show live camera" />
        </Row>
      </Group>
      <MissionPads />
      <Group label="Missions">
        <DeleteAllRow />
      </Group>
    </>
  )
}

/** Starts the simulator over. The server says why not while something is flying. */
function ResetRow({ onDeclined }: { onDeclined: (reason: string | null) => void }) {
  const [resetting, setResetting] = useState(false)
  const reset = async () => {
    setResetting(true)
    onDeclined(null)
    const result = await sendCommand({ type: 'drone.reset' })
    setResetting(false)
    onDeclined(result && !result.accepted ? (result.reason ?? 'The request was not sent.') : null)
  }
  return (
    <Row label="Reset simulator">
      <Button variant="secondary" aria-label="Reset simulator" className="font-normal" disabled={resetting} onClick={() => void reset()}>
        {resetting ? 'Resetting…' : 'Reset'}
      </Button>
    </Row>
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
  const [declined, setDeclined] = useReason()
  return (
    <>
      <Group label="Connection" note={declined ? <span className="text-warn">{declined}</span> : connection.note}>
        <Row label="Fly">
          <FlightModeSwitch />
        </Row>
        <Row label="Status">
          <span role="status" className={cn(connection.warn && 'text-warn')}>
            {connection.status}
          </span>
        </Row>
        {connection.live && reading?.source === 'sim' && <ResetRow onDeclined={setDeclined} />}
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

type NumericLimit = Exclude<keyof SafetyLimits, 'allowFlips' | 'approvePlans' | 'missionPads'>

/** Each limit and the values offered for it, all inside the server's ranges. */
const PLAN_LIMITS: { key: NumericLimit; label: string; values: number[]; unit: string }[] = [
  { key: 'maxAltitudeCm', label: 'Maximum altitude', values: [100, 150, 200, 250, 300, 400, 500, 650], unit: ' cm' },
  { key: 'maxRadiusCm', label: 'Maximum distance from takeoff', values: [100, 200, 300, 500, 700, 1000], unit: ' cm' },
  { key: 'minBatteryPct', label: 'Minimum battery for takeoff', values: [10, 20, 30, 40, 50], unit: '%' },
]
const FLIGHT_SETTINGS: typeof PLAN_LIMITS = [
  { key: 'speedCmS', label: 'Speed', values: [10, 20, 30, 50, 70, 100], unit: ' cm/s' },
  { key: 'landBatteryPct', label: 'Land at battery', values: [10, 15, 20, 25, 30], unit: '%' },
]
const PAD_GAP: (typeof PLAN_LIMITS)[number] = {
  key: 'padGapCm',
  label: 'Gap between pads',
  values: [30, 50, 80, 100, 150, 200],
  unit: ' cm',
}

/** A printed pad's side. A move from pad to pad is the gap and one of these. */
const PAD_CM = 19.5

/** A numeric limit as a menu of the offered values. Disabled until the server says what it is. */
function LimitRow({
  limit: { key, label, values, unit },
  limits,
  change,
}: {
  limit: (typeof PLAN_LIMITS)[number]
  limits: SafetyLimits | null | undefined
  change: (next: Partial<SafetyLimits>) => Promise<void>
}) {
  const current = limits?.[key]
  // A value set on the command line may not be one of the offered ones.
  const offered = current === undefined || values.includes(current) ? values : [...values, current].sort((a, b) => a - b)
  return (
    <Row label={label}>
      <Picker
        label={label}
        value={String(current)}
        choices={current === undefined ? [] : offered.map((n) => ({ value: String(n), label: `${n}${unit}` }))}
        disabled={current === undefined}
        onChange={(value) => void change({ [key]: Number(value) })}
      />
    </Row>
  )
}

/** Mission pads, on the General page. A change the server refuses says why under the group. */
function MissionPads() {
  const { limits, problem, change } = useLimits()
  const pads = limits?.missionPads
  const gap = limits?.padGapCm
  return (
    <Group
      label="Mission pads"
      note={
        problem ? (
          <span role="status" className="text-warn">
            {problem}
          </span>
        ) : pads ? (
          <>
            Lay pads 1–4 in a square, rockets all pointing the same way: 2 ahead of 1, 3 right of 2, 4 right of 1. Take off over a
            pad.
            {gap !== undefined && ` The next pad is a ${Math.round(gap + PAD_CM)} cm move.`}
          </>
        ) : (
          'Without pads, horizontal moves are not measured.'
        )
      }
    >
      <Row label="Measure moves with pads">
        <Switch
          checked={pads === true}
          disabled={pads === undefined}
          onCheckedChange={(checked) => void change({ missionPads: checked })}
          aria-label="Measure moves with pads"
        />
      </Row>
      {pads && <LimitRow limit={PAD_GAP} limits={limits} change={change} />}
    </Group>
  )
}

function Safety() {
  const { limits, problem, change } = useLimits()
  const flips = limits?.allowFlips
  const approve = limits?.approvePlans
  return (
    <>
      <Group
        label="Approval"
        note={
          approve === false
            ? 'On the drone, plans fly as soon as they pass the limits below. Esc and /land still stop it.'
            : 'On the drone, nothing flies until you approve its plan. The simulator never asks.'
        }
      >
        <Row label="Approve each plan">
          <Switch
            checked={approve !== false}
            disabled={approve === undefined}
            onCheckedChange={(checked) => void change({ approvePlans: checked })}
            aria-label="Approve each plan"
          />
        </Row>
      </Group>
      <Group
        label="Flight limits"
        note="Plans beyond these limits are refused before flying."
      >
        {PLAN_LIMITS.map((limit) => (
          <LimitRow key={limit.key} limit={limit} limits={limits} change={change} />
        ))}
        <Row label="Allow flips">
          <Switch
            checked={flips === true}
            disabled={flips === undefined}
            onCheckedChange={(checked) => void change({ allowFlips: checked })}
            aria-label="Allow flips"
          />
        </Row>
      </Group>
      <Group
        label="In flight"
        note="The drone lands when the battery reaches the landing level."
      >
        {FLIGHT_SETTINGS.map((limit) => (
          <LimitRow key={limit.key} limit={limit} limits={limits} change={change} />
        ))}
      </Group>
      {problem && (
        <p role="status" className="px-1 text-xs text-warn">
          {problem}
        </p>
      )}
    </>
  )
}

/**
 * Settings, as a dialog over a dimmed page: pages on the left, the page on the right. The theme,
 * the live camera, mission pads and deleting the saved missions; which drone is flown, with its
 * telemetry; and the flight limits, which the backend holds and enforces. Esc is still Hold while a
 * run is going, so the dialog closes on Esc only when there is nothing to hold; otherwise use the
 * close button or click outside.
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
          'flex h-[min(640px,calc(100vh-48px))] w-[min(860px,calc(100vw-24px))] flex-col overflow-hidden bg-background sm:flex-row',
        )}
      >
        {/* On wide screens its first item sits on the title's line. */}
        <nav aria-label="Settings pages" className="flex shrink-0 gap-0.5 overflow-x-auto border-b-[0.5px] border-border p-3 sm:w-52 sm:flex-col sm:overflow-visible sm:border-r-[0.5px] sm:border-b-0 sm:pt-7">
          {PAGES.map(({ id, label, icon: Icon }) => (
            <button
              key={id}
              type="button"
              aria-current={page === id ? 'page' : undefined}
              onClick={() => setPage(id)}
              className={cn(
                'group flex h-9 w-full shrink-0 items-center gap-3 rounded-row px-3 text-left transition-colors duration-[120ms] ease-out hover:bg-accent focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none',
                page === id ? 'bg-accent font-medium' : 'text-text-secondary hover:text-foreground',
              )}
            >
              <Icon
                className={cn(
                  'size-[18px] shrink-0 transition-colors duration-[120ms] ease-out group-hover:text-foreground',
                  page === id ? 'text-foreground' : 'text-muted-foreground',
                )}
                strokeWidth={1.75}
                aria-hidden
              />
              {label}
            </button>
          ))}
        </nav>

        {/* The title and the close button stay put; only the page under them scrolls. The scrollbar's
            room is kept on every page, and in the header, so nothing shifts when one needs it. */}
        <div className="flex min-w-0 flex-1 flex-col">
          <div className="flex shrink-0 items-center justify-between px-5 pt-6 pr-[calc(1.25rem+10px)] pb-6 sm:px-8 sm:pt-8 sm:pr-[calc(2rem+10px)] sm:pb-8">
            <DialogTitle className="text-lg font-medium">{PAGES.find((p) => p.id === page)?.label}</DialogTitle>
            <DialogClose
              aria-label="Close settings"
              // A 36 px icon button like the rest, its glyph flush with the page's right edge.
              className={cn(buttonVariants({ variant: 'ghost', size: 'icon' }), '-mr-2.5')}
            >
              <X aria-hidden />
            </DialogClose>
          </div>
          <div className="scrollbar-quiet min-h-0 flex-1 overflow-y-auto px-5 pb-6 [scrollbar-gutter:stable] sm:px-8 sm:pb-8">
            <div className="space-y-8">
              {page === 'general' ? <General /> : page === 'drone' ? <DronePage /> : <Safety />}
            </div>
          </div>
        </div>
      </DialogContent>
    </Dialog>
  )
}
