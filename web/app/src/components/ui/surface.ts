/**
 * Shared class strings, so the same kind of thing looks the same everywhere. The values
 * share one system: a 4 px grid, 36 px rows, 16 px content inset, and nested radii
 * where inner = outer − padding (see the radius tokens in index.css).
 */

/** Keyboard focus on rows and inline controls: a 2 px ring, never the browser outline. */
export const FOCUS_RING = 'focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none'

/**
 * Keyboard focus on buttons: a 2 px outline set 2 px away from the button. Drawn tight against a
 * filled button, a ring reads as a border (an "outlined" Cancel next to a filled Delete); with the
 * gap it reads as focus, and the button keeps its own look.
 */
export const FOCUS_OUTLINE = 'focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring'

/** Hover and selection color changes: 120 ms ease-out, as measured in the reference. */
export const HOVER_TRANSITION = 'transition-colors duration-[120ms] ease-out'

/**
 * Menus, popovers, and the slash menu: a 14 px card on a 0.5 px hairline. With `p-1` the 10 px
 * rows inside (MENU_ITEM) sit 4 px in, so their corners run parallel to the card's.
 */
export const FLOATING_SURFACE =
  'rounded-dialog border-[0.5px] border-border-strong bg-popover text-popover-foreground shadow-lg'

/** Dialogs: the same 14 px card on a 1 px hairline (measured: 10%), lifted over the dimmed page. */
export const DIALOG_SURFACE = 'rounded-dialog border border-border-strong/50 shadow-2xl'

/**
 * One row in a menu or list inside a FLOATING_SURFACE: 36 px high, 10 px corners, and 12 px of
 * side padding, so with the surface's 4 px the text starts 16 px in (the card inset).
 */
export const MENU_ITEM = 'relative flex min-h-9 items-center gap-2.5 rounded-row px-3 text-sm select-none'

/**
 * The message box's frame: 24 px corners on a 0.5 px hairline, with a soft ring. The agent's question
 * card over it wears the same frame, so the two read as one piece. Inside it the 32 px round
 * buttons sit 8 px in (16 + 8), so their curves run parallel to the frame's.
 */
export const COMPOSER_FRAME =
  'rounded-composer border-[0.5px] border-border-strong/60 bg-card shadow-[0_2px_8px_-1px_rgb(0_0_0/0.05),0_1px_2px_0_rgb(0_0_0/0.03),0_0_0_1px_var(--composer-ring)]'

/** A faint line between the rows of a card, as wide as their text. */
export const ROWS =
  "[&>*+*]:relative [&>*+*]:before:pointer-events-none [&>*+*]:before:absolute [&>*+*]:before:inset-x-4 [&>*+*]:before:top-0 [&>*+*]:before:h-[0.5px] [&>*+*]:before:bg-border [&>*+*]:before:content-['']"
