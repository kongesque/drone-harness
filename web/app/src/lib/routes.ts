/**
 * The address bar names the open mission, like a chat app: `/` is New mission and `/c/<id>` is a
 * saved mission. Kept free of React and the browser so it can be tested.
 */
export type Route = { kind: 'home' } | { kind: 'chat'; id: string }

const CHAT_PREFIX = '/c/'

export function chatPath(id: string): string {
  return `${CHAT_PREFIX}${encodeURIComponent(id)}`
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
  return { kind: 'home' }
}
