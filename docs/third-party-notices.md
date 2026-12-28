# Third-party notices

Drone Harness is under the [MIT License](../LICENSE). That license covers our own work only. The files
below belong to other people and keep their own terms.

## Included, with an open license

| What | Where | License |
|---|---|---|
| The flight DSL, planner design and 75 evaluation scenarios are based on [Talk-to-Fly](https://github.com/jackm-morgan/Talk-to-Fly) | `server/src/drone_harness/flight/`, `server/src/drone_harness/planner/`, `server/src/drone_harness/eval/` | [MIT](#talk-to-fly-license) |
| Tello 3D model from [tello-sim](https://github.com/RobotX-Workshops/tello-sim) | `server/src/drone_harness/api/static/models/` | Apache 2.0, see `LICENSE-tello-sim` there |
| Photos for the simulated camera: a room, [Relax Inn Seaview Suite](https://polyhaven.com/a/relax_inn_seaview_suite) from Poly Haven, made smaller; a [backpack](https://www.flickr.com/photos/76696276@N00/48283093902) and a [bottle](https://www.flickr.com/photo.gne?id=34776192110) from Flickr, cut out (`bottle-red.png` is the same bottle, recoloured) | `server/src/drone_harness/realsim/room/` | CC0 |
| Models, textures and one photo in the simulator's room, listed below | `server/src/drone_harness/simroom/room.glb` | CC0 |

### The simulator's room

Everything in it is CC0. The models were joined, thinned and recoloured (the bottles), and the light was baked into their pictures.
`server/scripts/demo-room/sources.json` is the same list for the program that downloads them. The walls, windows, curtains, door, prints, television, plant pot,
rug, chair cane and landing mat are our own.

| From [Poly Haven](https://polyhaven.com/license) | |
|---|---|
| Furniture | [Modern Wooden Cabinet](https://polyhaven.com/a/modern_wooden_cabinet), [Wooden Display Shelves 01](https://polyhaven.com/a/wooden_display_shelves_01), [Small Wooden Table 01](https://polyhaven.com/a/small_wooden_table_01), [Wooden Table 02](https://polyhaven.com/a/wooden_table_02), [Modern Coffee Table 01](https://polyhaven.com/a/modern_coffee_table_01), [Side Table 01](https://polyhaven.com/a/side_table_01), [Mid Century Lounge Chair](https://polyhaven.com/a/mid_century_lounge_chair), [Drawer Cabinet](https://polyhaven.com/a/drawer_cabinet) |
| Plants | [Pachira Aquatica 01](https://polyhaven.com/a/pachira_aquatica_01), [Potted Plant 02](https://polyhaven.com/a/potted_plant_02), [Potted Plant 04](https://polyhaven.com/a/potted_plant_04) |
| Lamps and small things | [Industrial Pipe Lamp](https://polyhaven.com/a/industrial_pipe_lamp), [Modern Ceiling Lamp 01](https://polyhaven.com/a/modern_ceiling_lamp_01), [Wall Clock](https://polyhaven.com/a/wall_clock), [Decorative Book Set 01](https://polyhaven.com/a/decorative_book_set_01), [Food Apple 01](https://polyhaven.com/a/food_apple_01), [Wooden Bowl 01](https://polyhaven.com/a/wooden_bowl_01), [Wooden Bowl 02](https://polyhaven.com/a/wooden_bowl_02), [Ceramic Vase 02](https://polyhaven.com/a/ceramic_vase_02) |
| Textures and the view outside | [Herringbone Parquet](https://polyhaven.com/a/herringbone_parquet), [Beige Wall 001](https://polyhaven.com/a/beige_wall_001), [Curly Teddy Natural](https://polyhaven.com/a/curly_teddy_natural), [Rough Linen](https://polyhaven.com/a/rough_linen), [Meadow](https://polyhaven.com/a/meadow) |

| From [BlenderKit](https://www.blenderkit.com/docs/licenses/), each marked CC0 there on December 27, 2026 | |
|---|---|
| Backpack | [Leather Bag](https://www.blenderkit.com/asset-gallery-detail/e56f4712-6d4b-4524-8cfa-3061c24f3834/) |
| Couch | [Cotton Sofa](https://www.blenderkit.com/asset-gallery-detail/b392d0fb-a04c-41da-9f13-831d91a63ed0/) |
| Floor lamp | [ÅRSTID Floor lamp](https://www.blenderkit.com/asset-gallery-detail/cd259516-4f81-48a5-9097-77789637cbf4/) |
| Chair | [Wooden Chair](https://www.blenderkit.com/asset-gallery-detail/30ad483f-9438-4758-9fab-d0ff1caab348/) |
| Open book | [dl_open_book](https://www.blenderkit.com/asset-gallery-detail/62c5deaf-3d39-4a10-8c6d-24da0dfc8d88/) |
| Both bottles | [Water Bottle](https://www.blenderkit.com/asset-gallery-detail/69386254-0c7d-4c41-94ec-72dbf7155fe6/) |

## Not included: you download these yourself

- [uv](https://docs.astral.sh/uv/) manages the Python environment and installs server packages.
- [Ollama](https://ollama.com) runs local models for the evaluation.
- [Ultralytics](https://github.com/ultralytics/ultralytics) and its YOLO26 model, which `find` sees with (the optional
  `vision` extra): AGPL-3.0.
- Gemma 4 E4B by Google, the local model in the message box: Apache 2.0.
- The Talk-to-Fly paper, © 2026 IEEE: read it at [IEEE Xplore](https://doi.org/10.1109/ICAC70325.2026.11712334).
- The RoboMaster TT SDK 3.0 User Guide, © 2021 Ryze Tech: download it from [DJI](https://dl.djicdn.com/downloads/RoboMaster%20TT/Tello_SDK_3.0_User_Guide_en.pdf).
- The Python and npm packages the project installs, such as [Three.js](https://threejs.org) (MIT):
  each has its own license.

## Talk-to-Fly license

```text
MIT License

Copyright (c) 2026 Jack Morgan

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```
