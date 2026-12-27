import * as THREE from 'three'
import { GLTFLoader, type GLTF } from 'three/addons/loaders/GLTFLoader.js'
import shade from '@simroom/shade.glsl?raw'
import { between, hiddenSides, type Point, type RoomBounds, type Side } from './chaseCamera'
import { DRONE_CAMERA, lookingAt } from './droneCamera'

/**
 * The simulator's room in the 3D view. The server draws the drone's camera from the same file with the same arithmetic
 * (`shade.glsl`), so what stands in one stands in the other. All light is in the file: the page adds the drone's shadow.
 */

const VERTEX = `
#ifdef LEAF
attribute vec4 color;
varying vec3 vLight;
#endif
#ifdef LIT
attribute vec2 uv1;
varying vec2 vLightAt;
#endif
varying vec2 vAt;
varying vec3 vPlace;
void main() {
  vAt = uv;
  #ifdef LEAF
  vLight = color.rgb;
  #endif
  #ifdef LIT
  vLightAt = uv1;
  #endif
  vec4 place = modelMatrix * vec4(position, 1.0);
  vPlace = place.xyz;
  gl_Position = projectionMatrix * viewMatrix * place;
}`

const FRAGMENT = `
uniform sampler2D picture;
uniform sampler2D lightPicture;
uniform vec3 paint;
uniform float most;
uniform float shoulder;
uniform float shown;
uniform vec3 drone;
varying vec2 vAt;
varying vec3 vPlace;
#ifdef LEAF
varying vec3 vLight;
#endif
#ifdef LIT
varying vec2 vLightAt;
#endif
${shade}
void main() {
  // Something half gone is drawn in half of its pixels, so that nothing has to be sorted or blended.
  if (shown < 0.995 && fract(52.9829189 * fract(dot(gl_FragCoord.xy, vec2(0.06711056, 0.00583715)))) >= shown) discard;
  vec4 own = vec4(1.0);
  #ifdef PICTURE
  own = texture2D(picture, vAt);
  #endif
  #ifdef HOLES
  if (own.a < 0.5) discard;
  #endif
  vec3 seen = own.rgb;
  #ifdef LIT
  seen = litColour(own.rgb * paint, texture2D(lightPicture, vLightAt).rgb, most, shoulder);
  #endif
  #ifdef LEAF
  seen = litColour(own.rgb * paint, vLight, most, shoulder);
  #endif
  // The drone's soft shadow, on what faces up below it.
  float above = drone.y - vPlace.y;
  if (above > -0.02) {
    vec3 up = normalize(cross(dFdx(vPlace), dFdy(vPlace)));
    float wide = 0.075 + 0.075 * above;
    float under = 1.0 - smoothstep(wide * 0.45, wide * 1.7, distance(drone.xz, vPlace.xz));
    seen *= 1.0 - 0.62 * under * smoothstep(0.6, 0.9, abs(up.y)) / (1.0 + 1.1 * max(above, 0.0));
  }
  gl_FragColor = vec4(onScreen(seen), 1.0);
}`

interface Piece {
  mesh: THREE.Object3D
  materials: THREE.ShaderMaterial[]
  wall?: Side
  low: Point
  high: Point
  shown: number
}

export interface Room {
  group: THREE.Group
  bounds: RoomBounds
  /** Puts the pictures on the graphics card a few at a time, so that the page never stops for them. */
  prepare: (renderer: THREE.WebGLRenderer, camera: THREE.Camera, stopped: () => boolean) => Promise<void>
  /** `inside`: how much of the room is there at all, 0 to 1. Then what stands between viewer and drone goes.
   * Returns whether anything is coming or going. */
  update: (viewer: Point, drone: Point, inside: number, seconds: number) => boolean
  dispose: () => void
}

/** What stands in the way fades in this many seconds; the drone's rig is allowed to brush past small things. */
const FADE_S = 0.22

export async function buildRoom(bytes: ArrayBuffer): Promise<Room> {
  const gltf: GLTF = await new GLTFLoader().parseAsync(bytes, '')
  const about = gltf.scene.userData as { room: RoomBounds; shoulder: number }
  const group = new THREE.Group()
  const textures = new Set<THREE.Texture>()
  const drone = { value: new THREE.Vector3() }
  const pieces: Piece[] = []
  const nodes = [...gltf.scene.children]
  const made = new Map<number, Promise<THREE.ShaderMaterial>>()

  const texture = async (index: number, colour: boolean) => {
    const map = (await gltf.parser.getDependency('texture', index)) as THREE.Texture
    map.colorSpace = colour ? THREE.SRGBColorSpace : THREE.NoColorSpace
    map.anisotropy = 8
    textures.add(map)
    return map
  }
  const material = async (index: number) => {
    const source = gltf.parser.json.materials[index]
    const surface = source.pbrMetallicRoughness
    const { mode, light = 1 } = source.extras as { mode: 'baked' | 'lit' | 'leaf'; light?: number }
    const picture = surface.baseColorTexture ? await texture(surface.baseColorTexture.index, true) : null
    const lightPicture = source.occlusionTexture ? await texture(source.occlusionTexture.index, false) : null
    return new THREE.ShaderMaterial({
      vertexShader: VERTEX,
      fragmentShader: FRAGMENT,
      side: source.doubleSided ? THREE.DoubleSide : THREE.FrontSide,
      toneMapped: false,
      defines: {
        ...(picture && { PICTURE: 1 }),
        ...(mode === 'lit' && { LIT: 1 }),
        ...(mode === 'leaf' && { LEAF: 1 }),
        ...(source.alphaMode === 'MASK' && { HOLES: 1 }),
      },
      uniforms: {
        picture: { value: picture },
        lightPicture: { value: lightPicture },
        paint: { value: new THREE.Vector3(...((surface.baseColorFactor as number[] | undefined)?.slice(0, 3) ?? [1, 1, 1])) },
        most: { value: light },
        shoulder: { value: about.shoulder },
        shown: { value: 1 },
        drone,
      },
    })
  }

  for (const node of nodes) {
    const materials: THREE.ShaderMaterial[] = []
    const meshes: THREE.Mesh[] = []
    node.traverse((object) => {
      if (object instanceof THREE.Mesh) meshes.push(object)
    })
    for (const mesh of meshes) {
      const index = gltf.parser.associations.get(mesh.material as THREE.Material)?.materials as number
      if (!made.has(index)) made.set(index, material(index))
      const own = await made.get(index)!
      ;(mesh.material as THREE.Material).dispose()
      mesh.material = own
      materials.push(own)
    }
    group.add(node)
    node.updateMatrixWorld(true)
    const box = new THREE.Box3().setFromObject(node)
    pieces.push({ mesh: node, materials, wall: node.userData.wall as Side | undefined, low: box.min, high: box.max, shown: 1 })
    node.traverse((object) => {
      object.matrixAutoUpdate = false
    })
  }

  // The floor, the rug and the landing mat are never in the way, nor are the books and vases: those are one piece all over the room.
  const canBeInTheWay = ({ low, high }: Piece) => high.y > 0.03 && Math.max(high.x - low.x, high.z - low.z) < 3
  return {
    group,
    bounds: about.room,
    async prepare(renderer, camera, stopped) {
      await renderer.compileAsync(group, camera)
      for (const map of textures) {
        if (stopped()) return
        renderer.initTexture(map)
        await new Promise((next) => setTimeout(next, 0))
      }
    },
    update(viewer, at, inside, seconds) {
      drone.value.set(at.x, at.y, at.z)
      let fading = group.visible !== inside > 0 || (inside > 0 && inside < 1)
      group.visible = inside > 0
      if (!group.visible) return fading
      const hidden = hiddenSides(about.room, viewer)
      for (const piece of pieces) {
        const inTheWay = piece.wall ? hidden.has(piece.wall) : canBeInTheWay(piece) && between(viewer, at, piece.low, piece.high)
        const goal = inTheWay ? 0 : 1
        if (piece.shown !== goal) fading = true
        piece.shown = seconds <= 0 ? goal : piece.shown + Math.max(-seconds / FADE_S, Math.min(seconds / FADE_S, goal - piece.shown))
        const shown = piece.shown * inside
        piece.mesh.visible = shown > 0.01
        for (const each of piece.materials) each.uniforms.shown.value = shown
      }
      return fading
    },
    dispose() {
      group.traverse((object) => {
        if (object instanceof THREE.Mesh) object.geometry.dispose()
      })
      for (const piece of pieces) for (const each of piece.materials) each.dispose()
      for (const map of textures) {
        map.dispose()
        if (typeof ImageBitmap !== 'undefined' && map.image instanceof ImageBitmap) map.image.close()
      }
    },
  }
}

const CONE_M = 1.5

/** Where the drone's camera looks: a faint beam of light that ends in the air. For the drone's group, whose front is -Z. */
export function createViewCone(): THREE.Mesh<THREE.BufferGeometry, THREE.ShaderMaterial> {
  const corners = [[0, 0], [1, 0], [1, 1], [0, 1]].map(([across, down]) => {
    const { x, y, z } = lookingAt({ yaw: 0 }, across, down)
    return new THREE.Vector3(x, y, z).multiplyScalar(CONE_M)
  })
  const points: number[] = []
  const along: number[] = []
  corners.forEach((corner, index) => {
    const next = corners[(index + 1) % corners.length]
    points.push(0, 0, 0, ...corner.toArray(), ...next.toArray())
    along.push(0, 1, 1)
  })
  const geometry = new THREE.BufferGeometry()
  geometry.setAttribute('position', new THREE.Float32BufferAttribute(points, 3))
  geometry.setAttribute('along', new THREE.Float32BufferAttribute(along, 1))
  const material = new THREE.ShaderMaterial({
    transparent: true,
    depthWrite: false,
    side: THREE.DoubleSide,
    toneMapped: false,
    uniforms: { strength: { value: 0 } },
    vertexShader: 'attribute float along; varying float vAlong; void main() { vAlong = along; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }',
    fragmentShader: 'uniform float strength; varying float vAlong; void main() { gl_FragColor = vec4(1.0, 1.0, 0.97, strength * (1.0 - vAlong) * (1.0 - vAlong)); }',
  })
  const cone = new THREE.Mesh(geometry, material)
  cone.name = `view cone ${DRONE_CAMERA.width}x${DRONE_CAMERA.height}`
  cone.renderOrder = 2
  return cone
}
