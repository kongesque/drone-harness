# Tello visual asset

`tello.glb` is copied unchanged from RobotX-Workshops/tello-sim:

- Source: https://github.com/RobotX-Workshops/tello-sim/blob/05dd42b4c246bcf888e3ff794c74ea2b01683d41/tello_sim/entities/tello.glb
- Repository revision: `05dd42b4c246bcf888e3ff794c74ea2b01683d41`
- Git blob: `c8feec9c74cb1e9b084f0ac0bd8cd1962b44505f`
- SHA-256: `f4f58f35e71303074c90e9a2b8abfbf7587d46a0ef80f8cc59df0a20a78f663c`
- License supplied by the source repository: Apache 2.0; see `LICENSE-tello-sim`.

The viewer uniformly scales and centers the asset to match the previous visual
footprint (1.34 scene meters), with its underside aligned to the existing
telemetry display offset. This is an enlarged visual representation, not a
change to the simulated vehicle's physical dimensions or parameters. The
asset's glTF scene transform already converts its Blender Z-up geometry into
Y-up, with the front camera facing viewer-local -Z (north at zero heading).

The four original propeller meshes (`_gltfNode_12` through `_gltfNode_15`)
rotate around pivots centered on their own motor hubs. The asset's original
Z-up axes are retained under its glTF scene transform. Reparenting preserves
each mesh's initial world pose; body, motors, and guards remain stationary
relative to the drone. Adjacent rotors counter-rotate, accelerating while armed
and coasting to a stop after disarming. Angular speed is a visual animation,
not measured motor RPM. No translucent replacement discs are used.

The source GLB and its embedded textures remain unchanged; no environments or
other entity models from the source repository are included.
