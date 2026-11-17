import telloModelUrl from '@tello-model/tello.glb?url'

/**
 * The Tello model's bytes, fetched once per page. The file is large (about 18 MB), so the 3D view
 * asks for it as soon as the live panel mounts, alongside the Three.js chunk rather than after it,
 * and every later view (reopening the panel, another mission, a mode switch) reuses the same bytes
 * instead of downloading them again. A failed fetch is forgotten, so the next view tries again.
 */
let bytes: Promise<ArrayBuffer> | null = null

export function loadTelloModel(): Promise<ArrayBuffer> {
  if (!bytes) {
    const request = fetch(telloModelUrl).then((response) => {
      if (!response.ok) throw new Error(`Model: HTTP ${response.status}`)
      return response.arrayBuffer()
    })
    bytes = request
    request.catch(() => {
      if (bytes === request) bytes = null
    })
  }
  return bytes
}
