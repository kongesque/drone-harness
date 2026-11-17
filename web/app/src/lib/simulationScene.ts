import * as THREE from 'three'

/** A small local stand-in stays visible while the detailed asset loads or fails. */
export function createStandIn(): THREE.Group {
  const group = new THREE.Group()
  const body = new THREE.MeshStandardMaterial({ color: '#9b9b9b', roughness: 0.6 })
  const dark = new THREE.MeshStandardMaterial({ color: '#303030', roughness: 0.8 })
  const center = new THREE.Mesh(new THREE.BoxGeometry(0.16, 0.06, 0.2), body)
  group.add(center)
  const eye = new THREE.Mesh(new THREE.BoxGeometry(0.06, 0.035, 0.01), dark)
  eye.position.set(0, 0, -0.105)
  group.add(eye)
  for (const x of [-0.12, 0.12]) {
    for (const z of [-0.12, 0.12]) {
      const arm = new THREE.Mesh(new THREE.BoxGeometry(0.18, 0.018, 0.025), dark)
      arm.rotation.y = x * z > 0 ? -Math.PI / 4 : Math.PI / 4
      arm.position.set(x / 2, -0.01, z / 2)
      const guard = new THREE.Mesh(new THREE.TorusGeometry(0.055, 0.006, 6, 24), dark)
      guard.rotation.x = Math.PI / 2
      guard.position.set(x, 0, z)
      group.add(arm, guard)
    }
  }
  return group
}

/** glTF meshes share materials, textures, and bitmaps. Release each resource once. */
export function disposeScene(root: THREE.Object3D): void {
  const geometries = new Set<THREE.BufferGeometry>()
  const materials = new Set<THREE.Material>()
  const textures = new Set<THREE.Texture>()
  const bitmaps = new Set<ImageBitmap>()
  root.traverse((object) => {
    if (object instanceof THREE.Mesh || object instanceof THREE.Line || object instanceof THREE.Sprite) {
      geometries.add(object.geometry)
      for (const material of Array.isArray(object.material) ? object.material : [object.material]) {
        materials.add(material)
        for (const value of Object.values(material)) {
          if (!(value instanceof THREE.Texture)) continue
          textures.add(value)
          if (typeof ImageBitmap !== 'undefined' && value.image instanceof ImageBitmap) bitmaps.add(value.image)
        }
      }
    }
  })
  geometries.forEach((geometry) => geometry.dispose())
  textures.forEach((texture) => texture.dispose())
  materials.forEach((material) => material.dispose())
  bitmaps.forEach((bitmap) => bitmap.close())
}
