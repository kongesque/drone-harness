# Third-party notices

Drone Harness is under the [MIT License](LICENSE). That license covers our own work only. The files
below belong to other people and keep their own terms.

## Included, with an open license

| What | Where | License |
|---|---|---|
| [Talk-to-Fly](https://github.com/jackm-morgan/Talk-to-Fly): the flight DSL, the planner design and the 75 evaluation scenarios are based on it | `server/src/drone_harness/flight/`, `planner/`, `eval/` | MIT, below |
| [Three.js](https://threejs.org) r187 | `server/src/drone_harness/api/static/lib/` | MIT, see `LICENSE` there |
| Tello 3D model from [tello-sim](https://github.com/RobotX-Workshops/tello-sim) | `server/src/drone_harness/api/static/models/` | Apache 2.0, see `LICENSE-tello-sim` there |

## Included, not open: the MIT License does not cover these

| What | Where | Owner |
|---|---|---|
| The Talk-to-Fly paper | `docs/papers/talk-to-fly.pdf` | © 2026 IEEE |
| The RoboMaster TT user guide | `docs/references/robomaster-tt-toolkit/docs/user-guide.pdf` | © 2021 Ryze Tech, all rights reserved |

## Not included: you download these yourself

- Gemma 4 E4B by Google, the local model in the message box: Apache 2.0.
- The Python and npm packages the project installs: each has its own license.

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
