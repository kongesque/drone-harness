import { describe, expect, it } from 'vitest'
import text from '@simroom/views.json?raw'
import { DRONE_CAMERA, inPicture, lookingAt } from './droneCamera'
import { simulationTrack } from './simulator'

const { views }: { views: { pose: number[]; place: number[]; pixel: number[] }[] } = JSON.parse(text)

/** A pose of the simulator (forward, right, up, heading) as the page gets it: a truth sample, through the page's own code. */
function sceneAt([x, y, z, heading]: number[]) {
  const truth = [{ t: 0, altitudeCm: z * 100, yawDeg: 0, xCm: x * 100, yCm: y * 100, headingDeg: heading, flying: true }]
  return simulationTrack([], truth).samples[0].pose
}

describe('the drone camera, as the server draws it', () => {
  it('has every place where the server has it', () => {
    // server/tests/test_simroom.py checks the server against the same poses and pixels.
    expect(views.length).toBeGreaterThan(10)
    for (const { pose, place, pixel } of views) {
      const [x, y, z] = place
      const seen = inPicture(sceneAt(pose), { x: y, y: z, z: -x })
      expect(seen!.across * DRONE_CAMERA.width).toBeCloseTo(pixel[0], 1)
      expect(seen!.down * DRONE_CAMERA.height).toBeCloseTo(pixel[1], 1)
    }
  })

  it('looks along the line to that place', () => {
    for (const { pose, place, pixel } of views) {
      const at = sceneAt(pose)
      const way = lookingAt(at, pixel[0] / DRONE_CAMERA.width, pixel[1] / DRONE_CAMERA.height)
      const [x, y, z] = place
      const to = { x: y - at.x, y: z - at.y, z: -x - at.z }
      const cosine = (way.x * to.x + way.y * to.y + way.z * to.z) / (Math.hypot(way.x, way.y, way.z) * Math.hypot(to.x, to.y, to.z))
      expect(cosine).toBeCloseTo(1, 6)
    }
  })

  it('sees nothing behind it', () => {
    expect(inPicture(sceneAt([0, 0, 1, 0]), { x: 0, y: 1, z: 2 })).toBeNull()
  })
})
