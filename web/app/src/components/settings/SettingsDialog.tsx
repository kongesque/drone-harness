import { useState } from 'react'
import { sendCommand } from '@/commands/channel'
import { FlightModeSwitch } from '@/components/mission/FlightModeSwitch'
import { Cpu, Drone, Settings, ShieldCheck, X, type LucideIcon } from 'lucide-react'
import { DeleteAllMissionsDialog } from '@/components/layout/MissionActions'
import { Dialog, DialogClose, DialogContent, DialogTitle } from '@/components/ui/dialog'
import { Button, buttonVariants } from '@/components/ui/button'
import { Picker } from '@/components/ui/picker'
import { DIALOG_SURFACE, FOCUS_RING, HOVER_TRANSITION } from '@/components/ui/surface'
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
import { ModelsPage } from './ModelsPage'
import { Group, Row } from './parts'
import { THEME_LABEL, useThemeStore, type ThemePreference } from '@/store/theme'

const PAGES: { id: SettingsPage; label: string; icon: LucideIcon }[] = [
  { id: 'general', label: 'General', icon: Settings },
  { id: 'models', label: 'Models', icon: Cpu },
  { id: 'drone', label: 'Drone', icon: Drone },
  { id: 'safety', label: 'Safety', icon: ShieldCheck },
]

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
        className="font-normal text-text-secondary hover:text-danger disabled:text-muted-foreground"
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
      <Button variant="secondary" aria-label="Reset simulator" className="font-normal text-text-secondary hover:text-foreground" disabled={resetting} onClick={() => void reset()}>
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

type NumericLimit = Exclude<keyof SafetyLimits, 'allowFlips' | 'approvePlans' | 'approveReplans' | 'missionPads'>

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
  const replans = limits?.approveReplans
  return (
    <>
      <Group
        label="Approval"
        note={
          (approve === false
            ? 'On the drone, a plan flies as soon as it passes the limits below. '
            : 'On the drone, a plan waits until you approve it. ') +
          (replans === false
            ? 'If a step fails, the new plan flies at once. Esc and /land still stop it.'
            : 'If a step fails, the drone hovers until you approve the new plan.') +
          ' The simulator never asks.'
        }
      >
        <Row label="Approve first plan">
          <Switch
            checked={approve !== false}
            disabled={approve === undefined}
            onCheckedChange={(checked) => void change({ approvePlans: checked })}
            aria-label="Approve first plan"
          />
        </Row>
        <Row label="Approve replans">
          <Switch
            checked={replans !== false}
            disabled={replans === undefined}
            onCheckedChange={(checked) => void change({ approveReplans: checked })}
            aria-label="Approve replans"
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
        <p role="status" className="px-4 text-xs text-warn">
          {problem}
        </p>
      )}
    </>
  )
}

/**
 * Settings, as a dialog over a dimmed page: pages on the left, the page on the right. The theme,
 * the live camera, mission pads and deleting the saved missions; the models that plan; which drone is flown, with its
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
        // The dialog itself takes the focus: opened from a menu, its first tab would wear a ring.
        tabIndex={-1}
        onOpenAutoFocus={(event) => {
          event.preventDefault()
          ;(event.currentTarget as HTMLElement).focus()
        }}
        onEscapeKeyDown={(event) => {
          if (requestHoldIfPossible()) event.preventDefault()
        }}
        className={cn(
          DIALOG_SURFACE,
          'flex h-[min(640px,calc(100vh-48px))] w-[min(860px,calc(100vw-24px))] flex-col overflow-hidden bg-background sm:flex-row',
        )}
      >
        {/* On wide screens its first item sits on the title's line. */}
        <nav aria-label="Settings pages" className="flex shrink-0 gap-1 border-b-[0.5px] border-border p-3 pr-14 sm:w-52 sm:flex-col sm:gap-0.5 sm:border-b-0 sm:pt-7 sm:pr-0">
          {PAGES.map(({ id, label, icon: Icon }) => (
            <button
              key={id}
              type="button"
              aria-current={page === id ? 'page' : undefined}
              onClick={() => setPage(id)}
              className={cn(
                'group flex h-9 flex-1 items-center justify-center gap-1.5 rounded-row px-1.5 text-left hover:bg-accent sm:w-full sm:flex-none sm:justify-start sm:gap-3 sm:px-3',
                HOVER_TRANSITION,
                FOCUS_RING,
                page === id ? 'bg-accent' : 'text-text-secondary hover:text-foreground',
              )}
            >
              <Icon
                className={cn(
                  // Four words fill a phone's row by themselves.
                  'size-4 shrink-0 group-hover:text-foreground max-sm:hidden',
                  HOVER_TRANSITION,
                  page === id ? 'text-foreground' : 'text-muted-foreground',
                )}
                aria-hidden
              />
              {label}
            </button>
          ))}
        </nav>

        {/* The title and the close button stay put; only the page under them scrolls. The scrollbar's
            room is kept on every page, so nothing shifts when one needs it. On a phone the lit tab is
            the title, and the close button ends the row of tabs. */}
        <div className="flex min-w-0 flex-1 flex-col">
          <DialogTitle className="shrink-0 pt-6 text-lg font-medium max-sm:sr-only sm:px-8 sm:pt-8 sm:pb-6">
            {PAGES.find((p) => p.id === page)?.label}
          </DialogTitle>
          <div className="scrollbar-quiet min-h-0 flex-1 overflow-y-auto pt-5 pr-2.5 pb-6 pl-5 [scrollbar-gutter:stable] sm:pt-0 sm:pr-[calc(2rem-10px)] sm:pb-8 sm:pl-8">
            <div className="space-y-8">
              {page === 'general' ? <General /> : page === 'models' ? <ModelsPage /> : page === 'drone' ? <DronePage /> : <Safety />}
            </div>
          </div>
        </div>
        {/* A 36 px icon button like the rest. On a wide screen its glyph is flush with the page's right edge. */}
        <DialogClose
          aria-label="Close settings"
          className={cn(buttonVariants({ variant: 'ghost', size: 'icon' }), 'absolute top-3 right-3 sm:top-7 sm:right-[1.375rem]')}
        >
          <X aria-hidden />
        </DialogClose>
      </DialogContent>
    </Dialog>
  )
}
