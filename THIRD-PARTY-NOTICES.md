# Third-party notices

Drone Harness is under the [MIT License](LICENSE). That license covers our own work only. The files
below belong to other people and keep their own terms.

## Included, with an open license

| What | Where | License |
|---|---|---|
| [Talk-to-Fly](https://github.com/jackm-morgan/Talk-to-Fly): the flight DSL, the planner design and the 75 evaluation scenarios are based on it | `server/src/drone_harness/flight/`, `planner/`, `eval/` | MIT, below |
| Tello 3D model from [tello-sim](https://github.com/RobotX-Workshops/tello-sim) | `server/src/drone_harness/api/static/models/` | Apache 2.0, see `LICENSE-tello-sim` there |
| Photos for the simulated camera: a room, [Relax Inn Seaview Suite](https://polyhaven.com/a/relax_inn_seaview_suite) from Poly Haven, made smaller; a [backpack](https://www.flickr.com/photos/76696276@N00/48283093902) and a [bottle](https://www.flickr.com/photo.gne?id=34776192110) from Flickr, cut out (`bottle-red.png` is the same bottle, recoloured) | `server/src/drone_harness/realsim/room/` | CC0 |

## Not included: you download these yourself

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
