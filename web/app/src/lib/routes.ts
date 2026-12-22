/**
 * The address bar names the open page, like a chat app: `/` is New mission, `/c/<id>` is a saved
 * mission, `/evaluation` compares the models, `/evaluation/feedback` shows the feedback experiment
 * and `/evaluation/<id>` is one run. The page was once called Benchmark, and `/benchmark` links
 * still open it. Kept free of React and the browser so it can be tested.
 */
export type EvaluationTab = 'models' | 'feedback'
/** `id` is the open run; null shows the tab. */
export interface EvaluationRoute {
  kind: 'evaluation'
  tab: EvaluationTab
  id: string | null
}
export type Route = { kind: 'home' } | { kind: 'chat'; id: string } | EvaluationRoute

const CHAT_PREFIX = '/c/'
const EVALUATION = '/evaluation'
const FEEDBACK = 'feedback'
/** The page's address, and the one it had before. */
const EVALUATION_PREFIXES = [EVALUATION, '/benchmark']

export function chatPath(id: string): string {
  return `${CHAT_PREFIX}${encodeURIComponent(id)}`
}

export function evaluationPath({ tab, id }: Pick<EvaluationRoute, 'tab' | 'id'>): string {
  if (id !== null) return `${EVALUATION}/${encodeURIComponent(id)}`
  return tab === 'feedback' ? `${EVALUATION}/${FEEDBACK}` : EVALUATION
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
  for (const prefix of EVALUATION_PREFIXES) {
    if (pathname.replace(/\/+$/, '') === prefix) return { kind: 'evaluation', tab: 'models', id: null }
    if (!pathname.startsWith(`${prefix}/`)) continue
    const id = segment(pathname, `${prefix}/`)
    if (id === FEEDBACK) return { kind: 'evaluation', tab: 'feedback', id: null }
    if (id !== null) return { kind: 'evaluation', tab: 'models', id }
  }
  return { kind: 'home' }
}
