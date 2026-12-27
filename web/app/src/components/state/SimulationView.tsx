import { useCallback, useEffect, useRef, useState } from 'react'
import * as THREE from 'three'
import { OrbitControls } from 'three/addons/controls/OrbitControls.js'
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js'
import type { TelemetryPoint } from '@/events'
import { PAD_POSE, type ScenePose } from '@/lib/simPose'
import { useMissionStore } from '@/store/mission'
import { simulationAt, simulationTrack, simulationTrail, snapSimulation, type SimulationSample } from '@/lib/simulator'
import { createStandIn, disposeScene, drawSimulationTrail } from '@/lib/simulationScene'
import { loadTelloModel } from '@/lib/telloModel'
import { angleBetween, CHASE, outside, reach, turned } from '@/lib/chaseCamera'
import { loadRoom } from '@/lib/roomFile'
import { buildRoom, createViewCone, type Room } from '@/lib/roomScene'
import { cn } from '@/lib/utils'
import { useLiveStore } from '@/store/live'

/**
 * The simulated TT in 3D, in the drone camera's 4:3 box: ground, grid, takeoff pad, the
 * Tello model with counter-rotating rotors, the flown trail, and a tether down to the ground.
 *
 * It follows the latest run's telemetry through a store subscription, so samples never re-render
 * React; the pose is interpolated on the event clock rather than eased toward each update. It uses the
 * simulator's world poses when available; older recordings use position estimates. Colors use theme
 * tokens and stay neutral, since color means state elsewhere in the UI. Drag to orbit; double-click resets the view.
 * There is no wheel zoom, so scrolling the panel over the view still scrolls the panel.
 *
 * With a `room` the drone flies in it: the drone has its real size, the view follows from behind and turns with it (not
 * with reduced motion), and what stands between the two is left out. Outside the room's walls, or if the room does not
 * load, it is the grid again.
 */

type Status = 'loading' | 'ready' | 'model-error' | 'context-lost'

/** The real TT is about 0.1 m across; it is drawn 0.36 m wide so it stays visible. */
const MODEL_FOOTPRINT_M = 0.36
/** The model's origin sits slightly below its skids; lift it so a landed drone rests on the pad. */
const MODEL_DROP_M = 0.07
const BODY_LIFT_M = 0.075
/** In the room, next to furniture, the drone has its real width. */
const REAL_SIZE = 0.5
/** The room comes and goes in this long when the drone flies through its walls. */
const ROOM_FADE_S = 0.6
/** How fast the view turns after the drone, and moves after it: the part of the way it makes up in a second, as a rate. */
const TURN_RATE = 2.4
const FOLLOW_RATE = 7
const CONE_STRENGTH = 0.3
const UP = new THREE.Vector3(0, 1, 0)
/**
 * How long the view waits for the Tello model before it shows the simple stand-in drone. A model
 * that arrives in time is the first drone you see, so there is no blocky drone swapped for the
 * real one; a slow or failed one still never leaves the simulator without an aircraft.
 */
const STAND_IN_AFTER_MS = 1500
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
    // A step lighter than the box in dark, so the black drone and its shadow stand out from the floor.
    ground: color(over('--accent', '#303030')),
    gridMajor: color(over('--border-strong', 'rgb(245 245 245 / 0.22)')),
    gridMinor: color(over('--border', 'rgb(245 245 245 / 0.06)')),
    pad: color(over('--muted', '#2a2a2a')),
    ring: color(over('--muted-foreground', '#8d8d8d')),
    trail: color(over('--foreground', '#f5f5f5')),
    tether: color(over('--muted-foreground', '#8d8d8d')),
  }
}

function latestTelemetry(): { runId: string | undefined; points: readonly TelemetryPoint[] } {
  const { mission } = useMissionStore.getState()
  const runId = mission.runOrder.at(-1)
  return { runId, points: runId ? (mission.runs[runId]?.telemetry ?? []) : [] }
}

export default function SimulationView({ onUnavailable, room: roomName }: { onUnavailable: () => void; room?: string }) {
  const host = useRef<HTMLDivElement>(null)
  const [status, setStatus] = useState<Status>('loading')
  // The scene fades in once there is a drone to show in it, rather than appearing empty first.
  const [revealed, setRevealed] = useState(false)
  const [revision, setRevision] = useState(0)

  const restart = useCallback(() => {
    setStatus('loading')
    setRevealed(false)
    setRevision((value) => value + 1)
  }, [])

  useEffect(() => {
    const container = host.current
    if (!container) return
    let disposed = false
    const abortModel = new AbortController()
    let lost = false
    let modelFailed = false
    const contextLost = (event: Event) => {
      event.preventDefault()
      lost = true
      setStatus('context-lost')
    }
    const contextRestored = restart

    let renderer: THREE.WebGLRenderer
    try {
      // The room asks for the processor's own graphics, where there are two: a local language model needs the other.
      renderer = new THREE.WebGLRenderer({ antialias: true, powerPreference: roomName ? 'low-power' : 'default' })
    } catch {
      onUnavailable()
      return
    }
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, roomName ? 1.5 : 2))
    renderer.shadowMap.enabled = true
    renderer.shadowMap.type = THREE.PCFShadowMap
    renderer.toneMapping = THREE.ACESFilmicToneMapping
    renderer.toneMappingExposure = 1.2
    renderer.domElement.className = 'block size-full cursor-grab active:cursor-grabbing'
    container.append(renderer.domElement)
    renderer.domElement.addEventListener('webglcontextlost', contextLost)
    renderer.domElement.addEventListener('webglcontextrestored', contextRestored)

    const scene = new THREE.Scene()
    scene.fog = new THREE.Fog(0x000000, 10, 30)
    const camera = new THREE.PerspectiveCamera(roomName ? 52 : 42, 4 / 3, 0.05, 120)
    camera.position.copy(CAMERA_HOME)

    const controls = new OrbitControls(camera, renderer.domElement)
    controls.target.copy(TARGET_HOME)
    controls.enableDamping = true
    controls.enableZoom = false
    controls.enablePan = false
    controls.maxPolarAngle = Math.PI / 2 - 0.02
    controls.update()

    // ---- the room, and the view that follows in it
    const still = window.matchMedia('(prefers-reduced-motion: reduce)')
    const bodyScale = roomName ? REAL_SIZE : 1
    let room: Room | null = null
    let inside = 0
    let followedYaw = 0
    /** Something changed that the drone and the view do not tell: draw the room once more. */
    let changed3d = true
    const drawnFrom = new THREE.Matrix4()
    const drawnDrone = new THREE.Matrix4()
    const arm = new THREE.Vector3() // from what is looked at to the viewer, before a wall shortens it
    const ahead = new THREE.Vector3()
    /** What the view looks at: a little ahead of the drone, so that it stands in the lower half of the picture. */
    const lookedAt = (from: THREE.Vector3) => ahead.set(0, 0.1, -0.35).applyAxisAngle(UP, followedYaw).add(from)
    const placeBehind = () => {
      followedYaw = euler.setFromQuaternion(drone.quaternion, 'YXZ').y
      const { x, y, z } = turned(CHASE, followedYaw)
      arm.set(x, y, z)
      controls.target.copy(lookedAt(drone.position))
      camera.position.copy(controls.target).add(arm)
      controls.update()
    }
    const resetView = () => {
      if (lost || modelFailed) {
        restart()
        return
      }
      controls.enableDamping = false
      controls.update()
      controls.enableDamping = true
      if (roomName) {
        placeBehind()
        return
      }
      camera.position.copy(CAMERA_HOME).add(drone.position)
      controls.target.copy(drone.position)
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

    // ---- trail and tether
    const trailGeometry = new THREE.BufferGeometry()
    const trailPositions = new THREE.BufferAttribute(new Float32Array(MAX_TRAIL * 3), 3).setUsage(THREE.DynamicDrawUsage)
    trailGeometry.setAttribute('position', trailPositions)
    trailGeometry.setDrawRange(0, 0)
    const trailMaterial = new THREE.LineBasicMaterial({ transparent: true, opacity: 0.7 })
    const trail = new THREE.Line(trailGeometry, trailMaterial)
    trail.frustumCulled = false
    scene.add(trail)
    const tetherGeometry = new THREE.BufferGeometry()
    tetherGeometry.setAttribute('position', new THREE.BufferAttribute(new Float32Array(6), 3))
    const tetherMaterial = new THREE.LineDashedMaterial({ dashSize: 0.1, gapSize: 0.1, transparent: true, opacity: 0.45 })
    const tether = new THREE.Line(tetherGeometry, tetherMaterial)
    tether.frustumCulled = false
    scene.add(tether)

    /** The grid and its pad lie under the room: they are drawn only where there is none. */
    const showGrid = (shown: boolean) => {
      for (const each of [ground, pad, ring, grid]) if (each) each.visible = shown
    }

    // ---- theme
    const applyPalette = () => {
      const palette = readPalette(container)
      scene.background = palette.background
      scene.fog!.color.copy(palette.background)
      groundMaterial.color.copy(palette.ground)
      padMaterial.color.copy(palette.pad)
      ringMaterial.color.copy(palette.ring)
      trailMaterial.opacity = roomName ? 0.35 : 0.7
      if (roomName) trailMaterial.color.set('#ffffff')
      else trailMaterial.color.copy(palette.trail)
      tetherMaterial.color.copy(palette.tether)
      if (grid) {
        scene.remove(grid)
        grid.dispose()
      }
      grid = new THREE.GridHelper(30, 30, palette.gridMajor, palette.gridMinor)
      grid.position.y = 0.002
      grid.visible = inside < 1
      changed3d = true
      scene.add(grid)
    }
    applyPalette()
    const themeWatcher = new MutationObserver(applyPalette)
    themeWatcher.observe(document.documentElement, { attributes: true, attributeFilter: ['class'] })

    // ---- the drone
    const drone = new THREE.Group()
    scene.add(drone)
    const euler = new THREE.Euler(0, 0, 0, 'YXZ')
    const cone = roomName ? createViewCone() : null
    if (cone) drone.add(cone)
    const rotors: THREE.Group[] = []
    let rotorSpeed = 0
    let loadedModel: THREE.Object3D | null = null
    const standIn = createStandIn()
    standIn.scale.setScalar(bodyScale)
    standIn.visible = false
    drone.add(standIn)
    // Shows the scene, with the stand-in drone when the model has not arrived (slow or failed).
    let roomDue = roomName !== undefined
    const reveal = () => {
      if (disposed || roomDue) return
      if (!loadedModel) standIn.visible = true
      changed3d = true
      setRevealed(true)
    }
    if (roomName) {
      loadRoom(roomName)
        .then(buildRoom)
        .then(async (built) => {
          if (!disposed) await built.prepare(renderer, camera, () => disposed)
          if (disposed) {
            built.dispose()
            return
          }
          room = built
          scene.add(built.group)
          inside = outside(built.bounds, targetPosition) > 0 ? 0 : 1
          showGrid(inside < 1)
          changed3d = true
        })
        .catch(() => {}) // the grid is there without it
        .finally(() => {
          roomDue = false
          if (loadedModel || standInDue) reveal()
        })
    }
    let standInDue = false
    const standInTimer = window.setTimeout(() => {
      standInDue = true
      reveal()
    }, STAND_IN_AFTER_MS)
    // A failed or slow asset must never leave the simulator with an invisible aircraft.
    const modelTimeout = window.setTimeout(() => {
      abortModel.abort()
      modelFailed = standInDue = true
      reveal()
      if (!disposed && !lost) setStatus('model-error')
    }, 15_000)
    const loader = new GLTFLoader()
    // The bytes are shared by every view on the page (see loadTelloModel); each view parses its own copy.
    const modelRequest = loadTelloModel().then((data) => loader.parseAsync(data, ''))
    void modelRequest.then((gltf) => {
        const visual = gltf.scene
        window.clearTimeout(modelTimeout)
        if (disposed || abortModel.signal.aborted) {
          disposeScene(visual)
          return
        }
        visual.updateMatrixWorld(true)
        const bounds = new THREE.Box3().setFromObject(visual)
        const size = bounds.getSize(new THREE.Vector3())
        const center = bounds.getCenter(new THREE.Vector3())
        const scale = (MODEL_FOOTPRINT_M * bodyScale) / Math.max(size.x, size.z)
        visual.scale.setScalar(scale)
        visual.position.set(-center.x * scale, -bounds.min.y * scale - MODEL_DROP_M * bodyScale, -center.z * scale)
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
        standIn.visible = false
        loadedModel = visual
        window.clearTimeout(standInTimer)
        reveal()
        if (!lost) setStatus('ready')
      }).catch(() => {
        window.clearTimeout(modelTimeout)
        window.clearTimeout(standInTimer)
        modelFailed = standInDue = true
        reveal()
        if (!disposed && !lost) setStatus('model-error')
      })

    // ---- telemetry
    const bodyLift = BODY_LIFT_M * bodyScale
    const targetPosition = new THREE.Vector3(0, bodyLift, 0)
    const targetRotation = new THREE.Quaternion()
    let flying = false
    let snapped = false
    let lastRun: string | undefined
    let lastPoints: readonly TelemetryPoint[] | null = null

    const applyPose = (pose: ScenePose) => {
      targetPosition.set(pose.x, pose.y + bodyLift, pose.z)
      targetRotation.setFromEuler(euler.set(pose.pitch, pose.yaw, pose.roll, 'YXZ'))
      if (!snapped) {
        drone.position.copy(targetPosition)
        drone.quaternion.copy(targetRotation)
        snapped = true
      }
    }

    let lastSession = useMissionStore.getState().mission.session
    let lastTruth: unknown
    let lastSampleT: number | undefined
    let lastSource: string | undefined
    let displaySamples: readonly SimulationSample[] = []
    let trailSamples: readonly SimulationSample[] = []
    let displayTime: number | undefined
    let sampleReceivedAt = performance.now()
    let runActive = false
    let wasWaiting = false
    const sync = () => {
      const { mission } = useMissionStore.getState()
      const { runId, points } = latestTelemetry()
      const run = runId ? mission.runs[runId] : undefined
      const truth = run?.truth
      if (points === lastPoints && runId === lastRun && truth === lastTruth && mission.session === lastSession) return
      const sessionChanged = mission.session !== lastSession
      const runChanged = runId !== lastRun
      if (runChanged) {
        snapped = false
        sampleReceivedAt = performance.now()
      }
      lastSession = mission.session
      lastRun = runId
      lastPoints = points
      lastTruth = truth
      const track = simulationTrack(points, truth ?? [])
      const sample = track.samples.at(-1)
      displaySamples = track.samples
      const changed = sessionChanged || runChanged || track.source !== lastSource || snapSimulation(lastSampleT, sample?.t)
      // A new follow-up run may arrive before its first sample. Keep the last known pose.
      if (sample) {
        if (changed) {
          snapped = false
          displayTime = sample.t
        }
        flying = sample.flying
        applyPose(sample.pose)
        if (changed && roomName) {
          placeBehind()
        } else if (changed) {
          const jump = drone.position.clone().sub(controls.target)
          controls.target.add(jump)
          camera.position.add(jump)
          controls.update()
        }
        if (sample.t !== lastSampleT || changed) sampleReceivedAt = performance.now()
      } else if (sessionChanged || !runId) {
        flying = false
        snapped = false
        applyPose(PAD_POSE)
        const jump = drone.position.clone().sub(controls.target)
        controls.target.add(jump)
        camera.position.add(jump)
        controls.update()
        displayTime = undefined
      }
      lastSampleT = sample?.t
      lastSource = track.source
      runActive = !!run && !run.finished
      trailSamples = simulationTrail(track.samples, MAX_TRAIL - 1) // reserve a vertex for the displayed pose
      trailGeometry.setDrawRange(0, 0)
    }
    sync()
    const unsubscribe = useMissionStore.subscribe(sync)

    // ---- size and loop
    let visible = false
    let intersecting = true
    const intersection = new IntersectionObserver(([entry]) => { intersecting = entry.isIntersecting })
    intersection.observe(container)
    const resize = new ResizeObserver(() => {
      const width = container.clientWidth
      const height = container.clientHeight
      visible = width > 0 && height > 0
      if (!visible) return
      renderer.setSize(width, height, false)
      changed3d = true
      camera.aspect = width / height
      camera.updateProjectionMatrix()
    })
    resize.observe(container)

    const drawTether = () => {
      const tetherPositions = tetherGeometry.getAttribute('position') as THREE.BufferAttribute
      tetherPositions.setXYZ(0, drone.position.x, 0.01, drone.position.z)
      tetherPositions.setXYZ(1, drone.position.x, drone.position.y, drone.position.z)
      tetherPositions.needsUpdate = true
      tether.computeLineDistances()
      tether.visible = inside < 1 && drone.position.y > bodyLift + 0.05
    }

    /** The view behind the drone. It turns with the drone, at the angle it was dragged to, and stays inside the walls. */
    const followRoom = (heading: number, dt: number) => {
      const calm = still.matches
      const turn = calm ? 0 : angleBetween(followedYaw, heading) * (1 - Math.exp(-TURN_RATE * dt))
      followedYaw += turn
      arm.applyAxisAngle(UP, turn)
      controls.target.lerp(lookedAt(drone.position), 1 - Math.exp(-FOLLOW_RATE * dt))
      camera.position.copy(controls.target).add(arm)
      controls.update() // adds what was dragged
      arm.copy(camera.position).sub(controls.target)
      if (room) {
        const gone = outside(room.bounds, drone.position) > 0
        const step = calm ? 1 : dt / ROOM_FADE_S
        inside = Math.min(1, Math.max(0, inside + (gone ? -step : step)))
        if (inside > 0) camera.position.copy(controls.target).addScaledVector(arm, 1 - inside * (1 - reach(room.bounds, controls.target, arm)))
        camera.lookAt(controls.target)
        if (room.update(camera.position, drone.position, inside, calm ? 0 : dt)) changed3d = true
        showGrid(inside < 1)
      }
      if (cone) {
        const strength = cone.material.uniforms.strength
        const target = flying ? CONE_STRENGTH * inside : 0
        const change = target - strength.value
        strength.value = Math.abs(change) < 0.002 ? target : strength.value + change * (1 - Math.exp(-4 * dt))
        if (change !== 0) changed3d = true
        cone.visible = strength.value > 0.01
      }
      drawTether()
    }

    let lastTime = performance.now()
    const shift = new THREE.Vector3()
    renderer.setAnimationLoop((time) => {
      const elapsedMs = Math.max(0, time - lastTime)
      const dt = Math.min(elapsedMs / 1000, 0.1) // capped, so easing stays smooth after a slow frame
      lastTime = time
      if (!visible || !intersecting || document.hidden || renderer.getContext().isContextLost()) {
        displayTime = undefined
        return
      }
      const latest = displaySamples.at(-1)
      if (latest) {
        const live = useLiveStore.getState().active
        // Advance the display clock at 1x live time; a saved mission shows its last pose at once.
        // It uses the whole time since the last frame: a capped step would fall behind on a slow computer
        // and never catch up. Chasing each 5 Hz sample with easing instead creates visible speed bursts.
        displayTime = live ? Math.min(latest.t, (displayTime ?? latest.t) + elapsedMs) : latest.t
        const displayed = simulationAt(displaySamples, displayTime)!
        flying = displayed.flying
        targetPosition.set(displayed.pose.x, displayed.pose.y + bodyLift, displayed.pose.z)
        targetRotation.setFromEuler(euler.set(displayed.pose.pitch, displayed.pose.yaw, displayed.pose.roll, 'YXZ'))
        drawSimulationTrail(trailGeometry, trailSamples, displayed)
      }
      const stale = useLiveStore.getState().active && (runActive || flying) && performance.now() - sampleReceivedAt > 2000
      wasWaiting = stale
      rotorSpeed += ((flying && !wasWaiting ? ROTOR_SPEED : 0) - rotorSpeed) * (1 - Math.exp(-7 * dt))
      if (rotorSpeed < 0.01) rotorSpeed = 0
      rotors.forEach((pivot, index) => {
        pivot.rotation.z = (pivot.rotation.z + (index % 2 ? -1 : 1) * rotorSpeed * dt) % (Math.PI * 2)
      })
      drone.position.copy(targetPosition)
      drone.quaternion.copy(targetRotation)
      if (roomName) {
        const heading = euler.setFromQuaternion(drone.quaternion, 'YXZ').y
        followRoom(heading, dt)
        camera.updateMatrixWorld()
        drone.updateMatrixWorld()
        // A drone that stands still costs nothing: the room is drawn again only when something in the picture moves.
        if (changed3d || rotorSpeed > 0 || !drawnFrom.equals(camera.matrixWorld) || !drawnDrone.equals(drone.matrixWorld)) {
          renderer.render(scene, camera)
          drawnFrom.copy(camera.matrixWorld)
          drawnDrone.copy(drone.matrixWorld)
          changed3d = false
        }
        return
      }
      // Follow the drone, keeping the angle you orbited to.
      shift.set(drone.position.x - controls.target.x, drone.position.y - controls.target.y, drone.position.z - controls.target.z)
      drawTether()
      shift.multiplyScalar(1 - Math.exp(-3 * dt))
      controls.target.add(shift)
      camera.position.add(shift)
      controls.update()
      renderer.render(scene, camera)
    })

    return () => {
      disposed = true
      abortModel.abort()
      window.clearTimeout(modelTimeout)
      window.clearTimeout(standInTimer)
      renderer.setAnimationLoop(null)
      unsubscribe()
      resize.disconnect()
      intersection.disconnect()
      themeWatcher.disconnect()
      renderer.domElement.removeEventListener('dblclick', resetView)
      renderer.domElement.removeEventListener('webglcontextlost', contextLost)
      renderer.domElement.removeEventListener('webglcontextrestored', contextRestored)
      controls.dispose()
      if (loadedModel) drone.remove(loadedModel)
      if (room) {
        scene.remove(room.group)
        room.dispose()
      }
      disposeScene(scene)
      if (loadedModel) disposeScene(loadedModel)
      renderer.dispose()
      if (!renderer.getContext().isContextLost()) renderer.forceContextLoss()
      renderer.domElement.remove()
    }
  }, [onUnavailable, revision, restart, roomName])

  return (
    <div className="relative size-full">
      <div
        ref={host}
        className={cn(
          'size-full transition-opacity duration-300 ease-soft motion-reduce:transition-none',
          revealed ? 'opacity-100' : 'opacity-0',
        )}
        role="img"
        aria-label="3D view of the simulated drone. Drag to orbit; double-click to reset the view."
      />
      {status !== 'ready' && (
        <p role="status" className="sr-only">
          {status === 'loading' ? 'Loading the Tello model…' : status === 'context-lost' ? '3D view interrupted. Double-click to retry.' : 'Using a simple drone. Double-click to retry the model.'}
        </p>
      )}
    </div>
  )
}
