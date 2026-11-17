/** One quiet loading circle while a saved mission opens, shown only if that takes a moment. */
export function ChatLoading() {
  return (
    <div role="status" aria-busy="true" className="flex min-h-0 flex-1 items-center justify-center">
      <span aria-hidden className="appear-late">
        <span className="block size-5 rounded-full border-2 border-foreground/15 border-t-foreground/70 motion-safe:animate-spin" />
      </span>
      <span className="sr-only">Loading mission…</span>
    </div>
  )
}
