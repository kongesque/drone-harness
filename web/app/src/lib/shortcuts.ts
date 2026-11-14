/** Modifier symbols for the current platform, used in tooltips: "⌘B" on a Mac, "Ctrl+B" elsewhere. */

function isMac(): boolean {
  return typeof navigator !== 'undefined' && /Mac|iPhone|iPad/.test(navigator.platform)
}

export function shortcutLabel(key: string, options: { alt?: boolean } = {}): string {
  if (isMac()) return `${options.alt ? '⌥' : ''}⌘${key}`.replace('⌥⌘', '⌘⌥')
  return `Ctrl+${options.alt ? 'Alt+' : ''}${key}`
}
