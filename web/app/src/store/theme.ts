import { create } from 'zustand'

/**
 * Light, dark, or follow the system. Dark is the default. The choice is a per-viewer convenience,
 * so it is kept in localStorage, where reading or writing may fail without breaking anything.
 * index.html applies the saved theme before first paint; this keeps it in step afterwards.
 */

export type ThemePreference = 'dark' | 'light' | 'system'
export const THEME_LABEL: Record<ThemePreference, string> = { dark: 'Dark', light: 'Light', system: 'System' }

const STORAGE_KEY = 'uav-ui.theme.v1'

export function resolveTheme(preference: ThemePreference, systemPrefersDark: boolean): 'dark' | 'light' {
  if (preference === 'system') return systemPrefersDark ? 'dark' : 'light'
  return preference
}

function load(): ThemePreference {
  try {
    const raw = localStorage.getItem(STORAGE_KEY)
    const saved: unknown = raw ? JSON.parse(raw) : null
    if (typeof saved === 'object' && saved !== null && 'preference' in saved) {
      if (saved.preference === 'light' || saved.preference === 'system') return saved.preference
    }
  } catch {
    // Storage unavailable or corrupt: use the default.
  }
  return 'dark'
}

export interface ThemeStore {
  preference: ThemePreference
  setPreference: (preference: ThemePreference) => void
}

export const useThemeStore = create<ThemeStore>()((set) => ({
  preference: load(),
  setPreference: (preference) => {
    set({ preference })
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify({ preference }))
    } catch {
      // The choice just will not be remembered.
    }
  },
}))

function apply(preference: ThemePreference, media: MediaQueryList): void {
  const theme = resolveTheme(preference, media.matches)
  document.documentElement.classList.toggle('dark', theme === 'dark')
  document.documentElement.style.colorScheme = theme
}

/** Keeps <html> in step with the preference, and with the system while it is "System". */
export function startThemeSync(): () => void {
  const media = window.matchMedia('(prefers-color-scheme: dark)')
  const update = () => apply(useThemeStore.getState().preference, media)
  update()
  media.addEventListener('change', update)
  const unsubscribe = useThemeStore.subscribe(update)
  return () => {
    media.removeEventListener('change', update)
    unsubscribe()
  }
}
