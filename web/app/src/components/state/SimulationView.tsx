import { useEffect, useRef, useState } from 'react'
import * as THREE from 'three'
import { OrbitControls } from 'three/addons/controls/OrbitControls.js'
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js'
import telloModelUrl from '@tello-model/tello.glb?url'
import type { TelemetryPoint } from '@/events'
import { PAD_POSE, scenePose, trailPoints, type ScenePose } from '@/lib/simPose'
import { useMissionStore } from '@/store/mission'

/**
 * The simulated TT in 3D, in the drone camera's 4:3 box. Adapted from the flight server's console
 * (server/src/drone_harness/api/static/viewer.js): ground, grid, takeoff pad, heading labels, the
 * Tello model with counter-rotating rotors, the flown trail, and a tether down to the ground.
 *
 * It follows the latest run's telemetry through a store subscription, so samples never re-render
 * React; the animation loop eases the drone toward each new pose. Horizontal position is the
 * server's dead-reckoned estimate (the TT has no GPS). Colors come from the theme tokens and stay
 * neutral, since color means state elsewhere in the UI. Drag to orbit; double-click resets the view.
 * There is no wheel zoom, so scrolling the panel over the view still scrolls the panel.
 */

type Status = 'loading' | 'ready' | 'model-error'

/** The real TT is about 0.1 m across; it is drawn 0.36 m wide so it stays visible. */
const MODEL_FOOTPRINT_M = 0.36
/** The model's origin sits slightly below its skids; lift it so a landed drone rests on the pad. */
const MODEL_DROP_M = 0.07
const BODY_LIFT_M = 0.075
const ROTOR_NAMES = ['_gltfNode_12', '_gltfNode_13', '_gltfNode_14', '_gltfNode_15']
const ROTOR_SPEED = 110 // rad/s while flying; visual only, the TT reports no motor RPM
const MAX_TRAIL = 2000
const CAMERA_HOME = new THREE.Vector3(1.7, 1.4, 2.2)
const TARGET_HOME = new THREE.Vector3(0, 0.5, 0)

interface Palette {
  background: THREE.Color
  ground: THREE.Color
  gridMajor: THREE.Color
  gridMinor: THREE.Color
  pad: THREE.Color
  ring: THREE.Color
  label: string
  labelStrong: string
  trail: THREE.Color
  tether: THREE.Color
}

/** Resolves a CSS token (hex, rgb, with or without alpha) to an opaque color drawn over `under`. */
function resolveColor(context: CanvasRenderingContext2D, value: string, under: string): string {
  context.clearRect(0, 0, 1, 1)
  context.fillStyle = under
  context.fillRect(0, 0, 1, 1)
  context.fillStyle = value
  context.fillRect(0, 0, 1, 1)
  const [r, g, b] = context.getImageData(0, 0, 1, 1).data
  return `rgb(${r}, ${g}, ${b})`
}

function readPalette(element: HTMLElement): Palette {
  const style = getComputedStyle(element)
  const token = (name: string) => style.getPropertyValue(name).trim()
  const canvas = document.createElement('canvas')
  canvas.width = canvas.height = 1
  const context = canvas.getContext('2d', { willReadFrequently: true })!
  const card = resolveColor(context, token('--card') || '#1f1f1f', '#000')
  const over = (name: string, fallback: string) => resolveColor(context, token(name) || fallback, card)
  const color = (css: string) => new THREE.Color(css)
  return {
    background: color(card),
    ground: color(over('--background', '#121212')),
    gridMajor: color(over('--border-strong', 'rgb(245 245 245 / 0.22)')),
    gridMinor: color(over('--border', 'rgb(245 245 245 / 0.06)')),
    pad: color(over('--muted', '#2a2a2a')),
    ring: color(over('--muted-foreground', '#8d8d8d')),
    label: over('--muted-foreground', '#8d8d8d'),
    labelStrong: over('--foreground', '#f5f5f5'),
    trail: color(over('--foreground', '#f5f5f5')),
    tether: color(over('--muted-foreground', '#8d8d8d')),
  }
}

function latestTelemetry(): { runId: string | undefined; points: readonly TelemetryPoint[] } {
  const { mission } = useMissionStore.getState()
  const runId = mission.runOrder.at(-1)
  return { runId, points: runId ? (mission.runs[runId]?.telemetry ?? []) : [] }
}

export default function SimulationView({ onUnavailable }: { onUnavailable: () => void }) {
  const host = useRef<HTMLDivElement>(null)
  const [status, setStatus] = useState<Status>('loading')

  useEffect(() => {
    const container = host.current
    if (!container) return
    let disposed = false

    let renderer: THREE.WebGLRenderer
    try {
      renderer = new THREE.WebGLRenderer({ antialias: true })
    } catch {
      onUnavailable()
      return
    }
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2))
    renderer.shadowMap.enabled = true
    renderer.shadowMap.type = THREE.PCFShadowMap
    renderer.toneMapping = THREE.ACESFilmicToneMapping
    renderer.toneMappingExposure = 1.2
    renderer.domElement.className = 'block size-full cursor-grab active:cursor-grabbing'
    container.append(renderer.domElement)

    const scene = new THREE.Scene()
    scene.fog = new THREE.Fog(0x000000, 10, 30)
    const camera = new THREE.PerspectiveCamera(42, 4 / 3, 0.05, 120)
    camera.position.copy(CAMERA_HOME)

    const controls = new OrbitControls(camera, renderer.domElement)
    controls.target.copy(TARGET_HOME)
    controls.enableDamping = true
    controls.enableZoom = false
    controls.enablePan = false
    controls.maxPolarAngle = Math.PI / 2 - 0.02
    controls.update()
    const resetView = () => {
      const offset = new THREE.Vector3(drone.position.x, 0, drone.position.z)
      camera.position.copy(CAMERA_HOME).add(offset)
      controls.target.copy(TARGET_HOME).add(offset)
      controls.update()
    }
    renderer.domElement.addEventListener('dblclick', resetView)

    // ---- lights and ground
    scene.add(new THREE.HemisphereLight('#ffffff', '#5a5a5a', 2.2))
    const sun = new THREE.DirectionalLight('#ffffff', 3.2)
    sun.position.set(-10, 20, 8)
    sun.castShadow = true
    sun.shadow.mapSize.set(1024, 1024)
    Object.assign(sun.shadow.camera, { left: -6, right: 6, top: 6, bottom: -6, near: 0.5, far: 60 })
    sun.shadow.bias = -0.0004
    scene.add(sun)

    const groundMaterial = new THREE.MeshStandardMaterial({ roughness: 1 })
    const ground = new THREE.Mesh(new THREE.PlaneGeometry(120, 120), groundMaterial)
    ground.rotation.x = -Math.PI / 2
    ground.position.y = -0.02
    ground.receiveShadow = true
    scene.add(ground)

    let grid: THREE.GridHelper | null = null
    const padMaterial = new THREE.MeshStandardMaterial({ roughness: 0.6 })
    const pad = new THREE.Mesh(new THREE.CylinderGeometry(0.34, 0.34, 0.02, 64), padMaterial)
    pad.position.y = 0.01
    pad.receiveShadow = true
    scene.add(pad)
    const ringMaterial = new THREE.MeshStandardMaterial({ roughness: 0.5 })
    const ring = new THREE.Mesh(new THREE.TorusGeometry(0.29, 0.006, 8, 80), ringMaterial)
    ring.rotation.x = Math.PI / 2
    ring.position.y = 0.022
    scene.add(ring)

    // ---- heading labels: forward is the takeoff heading (-Z)
    const labels = (
      [
        ['FWD', 0, -2.5, true],
        ['RIGHT', 2.5, 0, false],
        ['BACK', 0, 2.5, false],
        ['LEFT', -2.5, 0, false],
      ] as const
    ).map(([text, x, z, strong]) => {
      const canvas = document.createElement('canvas')
      canvas.width = 128
      canvas.height = 64
      const texture = new THREE.CanvasTexture(canvas)
      texture.colorSpace = THREE.SRGBColorSpace
      const sprite = new THREE.Sprite(new THREE.SpriteMaterial({ map: texture, transparent: true, depthTest: false }))
      sprite.position.set(x, 0.06, z)
      sprite.scale.set(0.5, 0.25, 1)
      scene.add(sprite)
      return { text, strong, canvas, texture }
    })

    // ---- trail and tether
    const trailGeometry = new THREE.BufferGeometry()
    trailGeometry.setAttribute('position', new THREE.BufferAttribute(new Float32Array(MAX_TRAIL * 3), 3))
    trailGeometry.setDrawRange(0, 0)
    const trailMaterial = new THREE.LineBasicMaterial({ transparent: true, opacity: 0.7 })
    const trail = new THREE.Line(trailGeometry, trailMaterial)
    trail.frustumCulled = false
    scene.add(trail)
    const tetherGeometry = new THREE.BufferGeometry()
    const tetherMaterial = new THREE.LineDashedMaterial({ dashSize: 0.1, gapSize: 0.1, transparent: true, opacity: 0.45 })
    const tether = new THREE.Line(tetherGeometry, tetherMaterial)
    scene.add(tether)

    // ---- theme
    const applyPalette = () => {
      const palette = readPalette(container)
      scene.background = palette.background
      scene.fog!.color.copy(palette.background)
      groundMaterial.color.copy(palette.ground)
      padMaterial.color.copy(palette.pad)
      ringMaterial.color.copy(palette.ring)
      trailMaterial.color.copy(palette.trail)
      tetherMaterial.color.copy(palette.tether)
      if (grid) {
        scene.remove(grid)
        grid.dispose()
      }
      grid = new THREE.GridHelper(30, 30, palette.gridMajor, palette.gridMinor)
      grid.position.y = 0.002
      scene.add(grid)
      for (const label of labels) {
        const context = label.canvas.getContext('2d')!
        context.clearRect(0, 0, label.canvas.width, label.canvas.height)
        context.fillStyle = label.strong ? palette.labelStrong : palette.label
        context.font = '500 30px system-ui, sans-serif'
        context.textAlign = 'center'
        context.fillText(label.text, 64, 43)
        label.texture.needsUpdate = true
      }
    }
    applyPalette()
    const themeWatcher = new MutationObserver(applyPalette)
    themeWatcher.observe(document.documentElement, { attributes: true, attributeFilter: ['class'] })

    // ---- the drone
    const drone = new THREE.Group()
    scene.add(drone)
    const rotors: THREE.Group[] = []
    let rotorSpeed = 0
    let loadedModel: THREE.Object3D | null = null
    new GLTFLoader().load(
      telloModelUrl,
      (gltf) => {
        const visual = gltf.scene
        if (disposed) {
          disposeTree(visual)
          return
        }
        visual.updateMatrixWorld(true)
        const bounds = new THREE.Box3().setFromObject(visual)
        const size = bounds.getSize(new THREE.Vector3())
        const center = bounds.getCenter(new THREE.Vector3())
        const scale = MODEL_FOOTPRINT_M / Math.max(size.x, size.z)
        visual.scale.setScalar(scale)
        visual.position.set(-center.x * scale, -bounds.min.y * scale - MODEL_DROP_M, -center.z * scale)
        visual.traverse((object) => {
          if (object instanceof THREE.Mesh) {
            object.castShadow = true
            object.receiveShadow = true
          }
        })
        // Each blade mesh turns about a pivot at its own hub, keeping its world pose.
        visual.updateMatrixWorld(true)
        for (const name of ROTOR_NAMES) {
          const blades = visual.getObjectByName(name)
          if (!(blades instanceof THREE.Mesh) || !blades.parent) continue
          blades.geometry.computeBoundingBox()
          const hub = blades.geometry.boundingBox!.getCenter(new THREE.Vector3())
          blades.localToWorld(hub)
          blades.parent.worldToLocal(hub)
          const pivot = new THREE.Group()
          pivot.position.copy(hub)
          blades.parent.add(pivot)
          pivot.attach(blades)
          rotors.push(pivot)
        }
        drone.add(visual)
        loadedModel = visual
        setStatus('ready')
      },
      undefined,
      () => {
        if (!disposed) setStatus('model-error')
      },
    )

    // ---- telemetry
    const targetPosition = new THREE.Vector3(0, BODY_LIFT_M, 0)
    const targetRotation = new THREE.Quaternion()
    const euler = new THREE.Euler(0, 0, 0, 'YXZ')
    let flying = false
    let snapped = false
    let lastRun: string | undefined
    let lastPoints: readonly TelemetryPoint[] | null = null

    const applyPose = (pose: ScenePose) => {
      targetPosition.set(pose.x, pose.y + BODY_LIFT_M, pose.z)
      targetRotation.setFromEuler(euler.set(pose.pitch, pose.yaw, pose.roll, 'YXZ'))
      tetherGeometry.setFromPoints([new THREE.Vector3(pose.x, 0.01, pose.z), targetPosition.clone()])
      tether.computeLineDistances()
      tether.visible = pose.y > 0.05
      if (!snapped) {
        drone.position.copy(targetPosition)
        drone.quaternion.copy(targetRotation)
        snapped = true
      }
    }

    const sync = () => {
      const { runId, points } = latestTelemetry()
      if (points === lastPoints && runId === lastRun) return
      if (runId !== lastRun) snapped = false
      lastRun = runId
      lastPoints = points
      const latest = points.at(-1)
      flying = !!latest && latest.flightState !== 'landed'
      applyPose(latest ? scenePose(latest) : PAD_POSE)
      const path = trailPoints(points).slice(-MAX_TRAIL)
      const positions = trailGeometry.getAttribute('position') as THREE.BufferAttribute
      path.forEach(([x, y, z], index) => positions.setXYZ(index, x, y + 0.02, z))
      positions.needsUpdate = true
      trailGeometry.setDrawRange(0, path.length)
    }
    sync()
    const unsubscribe = useMissionStore.subscribe(sync)

    // ---- size and loop
    let visible = false
    const resize = new ResizeObserver(() => {
      const width = container.clientWidth
      const height = container.clientHeight
      visible = width > 0 && height > 0
      if (!visible) return
      renderer.setSize(width, height, false)
      camera.aspect = width / height
      camera.updateProjectionMatrix()
    })
    resize.observe(container)

    let lastTime = performance.now()
    const shift = new THREE.Vector3()
    renderer.setAnimationLoop((time) => {
      const dt = Math.min((time - lastTime) / 1000, 0.1)
      lastTime = time
      if (!visible) return
      rotorSpeed += ((flying ? ROTOR_SPEED : 0) - rotorSpeed) * (1 - Math.exp(-7 * dt))
      if (rotorSpeed < 0.01) rotorSpeed = 0
      rotors.forEach((pivot, index) => {
        pivot.rotation.z = (pivot.rotation.z + (index % 2 ? -1 : 1) * rotorSpeed * dt) % (Math.PI * 2)
      })
      drone.position.lerp(targetPosition, 1 - Math.exp(-10 * dt))
      drone.quaternion.slerp(targetRotation, 1 - Math.exp(-10 * dt))
      // Follow the drone sideways, keeping the angle you orbited to.
      shift.set(drone.position.x - controls.target.x, 0, drone.position.z - controls.target.z)
      shift.multiplyScalar(1 - Math.exp(-3 * dt))
      controls.target.add(shift)
      camera.position.add(shift)
      controls.update()
      renderer.render(scene, camera)
    })

    return () => {
      disposed = true
      renderer.setAnimationLoop(null)
      unsubscribe()
      resize.disconnect()
      themeWatcher.disconnect()
      renderer.domElement.removeEventListener('dblclick', resetView)
      controls.dispose()
      if (loadedModel) drone.remove(loadedModel)
      disposeTree(scene)
      if (loadedModel) disposeTree(loadedModel)
      renderer.dispose()
      renderer.domElement.remove()
    }
  }, [onUnavailable])

  return (
    <div className="relative size-full">
      <div
        ref={host}
        className="size-full"
        role="img"
        aria-label="3D view of the simulated drone. Drag to orbit; double-click to reset the view."
      />
      {status !== 'ready' && (
        <p
          role="status"
          className="pointer-events-none absolute inset-x-0 bottom-3 text-center text-xs text-muted-foreground"
        >
          {status === 'loading' ? <span className="text-shimmer">Loading the Tello model…</span> : 'The Tello model could not load.'}
        </p>
      )}
    </div>
  )
}

/** Frees the GPU memory behind every mesh, line, and sprite under `root`. */
function disposeTree(root: THREE.Object3D): void {
  root.traverse((object) => {
    if (object instanceof THREE.Mesh || object instanceof THREE.Line || object instanceof THREE.Sprite) {
      object.geometry.dispose()
      const materials = Array.isArray(object.material) ? object.material : [object.material]
      for (const material of materials) {
        for (const value of Object.values(material)) if (value instanceof THREE.Texture) value.dispose()
        material.dispose()
      }
    }
  })
}
