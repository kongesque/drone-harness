/**
 * The address bar names the open mission, like a chat app: `/` is New mission and `/c/<id>` is a
 * saved mission. Kept free of React and the browser so it can be tested.
 */
export type Route = { kind: 'home' } | { kind: 'chat'; id: string }

const CHAT_PREFIX = '/c/'

export function chatPath(id: string): string {
  return `${CHAT_PREFIX}${encodeURIComponent(id)}`
}

/** What a path means. Anything unknown is the home page. */
export function parseRoute(pathname: string): Route {
  if (pathname.startsWith(CHAT_PREFIX)) {
    const rest = pathname.slice(CHAT_PREFIX.length).replace(/\/+$/, '')
    if (rest !== '' && !rest.includes('/')) {
      try {
        return { kind: 'chat', id: decodeURIComponent(rest) }
      } catch {
        // A malformed escape: treat it as unknown.
      }
    }
  }
  return { kind: 'home' }
}
