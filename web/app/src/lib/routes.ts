/**
 * The address bar names the open page, like a chat app: `/` is New mission, `/c/<id>` is a saved
 * mission, `/benchmark` lists the baseline runs and `/benchmark/<id>` is one of them. Kept free of
 * React and the browser so it can be tested.
 */
export type Route = { kind: 'home' } | { kind: 'chat'; id: string } | { kind: 'benchmark'; id: string | null }

const CHAT_PREFIX = '/c/'
const BENCHMARK = '/benchmark'

export function chatPath(id: string): string {
  return `${CHAT_PREFIX}${encodeURIComponent(id)}`
}

export function benchmarkPath(id: string | null = null): string {
  return id === null ? BENCHMARK : `${BENCHMARK}/${encodeURIComponent(id)}`
}

/** The one path segment after `prefix`, decoded; null when there is none or it is malformed. */
function segment(pathname: string, prefix: string): string | null {
  const rest = pathname.slice(prefix.length).replace(/\/+$/, '')
  if (rest === '' || rest.includes('/')) return null
  try {
    return decodeURIComponent(rest)
  } catch {
    return null
  }
}

/** What a path means. Anything unknown is the home page. */
export function parseRoute(pathname: string): Route {
  if (pathname.startsWith(CHAT_PREFIX)) {
    const id = segment(pathname, CHAT_PREFIX)
    if (id !== null) return { kind: 'chat', id }
  }
  if (pathname.replace(/\/+$/, '') === BENCHMARK) return { kind: 'benchmark', id: null }
  if (pathname.startsWith(`${BENCHMARK}/`)) {
    const id = segment(pathname, `${BENCHMARK}/`)
    if (id !== null) return { kind: 'benchmark', id }
  }
  return { kind: 'home' }
}
