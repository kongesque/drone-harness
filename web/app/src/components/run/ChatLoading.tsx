/** One quiet loading circle while a saved mission opens. */
export function ChatLoading() {
  return (
    <div role="status" aria-busy="true" className="flex min-h-0 flex-1 items-center justify-center">
      <span
        aria-hidden
        className="size-3.5 rounded-full border border-foreground/15 border-t-foreground/70 motion-safe:animate-spin"
      />
      <span className="sr-only">Loading mission…</span>
    </div>
  )
}
