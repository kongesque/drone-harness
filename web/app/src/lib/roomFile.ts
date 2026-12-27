import roomUrl from '@simroom/room.glb?url'

/** The rooms this page can draw, by the name a session gives (`session.started.room`). */
export const ROOMS: Record<string, string> = { 'living-room': roomUrl }

const requests = new Map<string, Promise<ArrayBuffer>>()

/** The room's bytes, fetched once per page. A failed fetch is forgotten, so the next view tries again. */
export function loadRoom(name: string): Promise<ArrayBuffer> {
  const known = requests.get(name)
  if (known) return known
  const url = ROOMS[name]
  const request = url
    ? fetch(url).then((response) => {
        if (!response.ok) throw new Error(`Room: HTTP ${response.status}`)
        return response.arrayBuffer()
      })
    : Promise.reject(new Error(`No room called ${name}`))
  requests.set(name, request)
  request.catch(() => requests.delete(name))
  return request
}
