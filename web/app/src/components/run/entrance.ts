import { createContext, useContext, useState } from 'react'

/**
 * Whether something that appears now should animate in. A mission that opens (a refresh, a saved
 * mission from the sidebar) arrives all at once: it is history, so it is simply there. Only what
 * arrives after that, as a run goes on, fades and slides in. RunThread turns this on once its
 * first frame has been painted.
 */
const EntranceContext = createContext(true)

export const EntranceProvider = EntranceContext.Provider

/**
 * The entrance animation classes for an element, decided once when it mounts: the classes if it
 * arrived after the view settled, nothing if it came with the view. Deciding once means a later
 * change cannot start the animation on something already on screen.
 */
export function useEntrance(classes: string): string | undefined {
  const animate = useContext(EntranceContext)
  const [mountedAnimated] = useState(animate)
  return mountedAnimated ? classes : undefined
}
