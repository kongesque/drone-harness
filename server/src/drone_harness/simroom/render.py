"""Draws the room as the drone's camera sees it: with the processor's own graphics if it has any, so that a graphics
card keeps its memory for a language model, else with the card, else with Mesa in software.

Everything here must run in the one thread that made the renderer: OpenGL is like that.
"""
from __future__ import annotations

import contextlib
import os
import sys

from drone_harness.simroom.scene import HEIGHT, SHADE, WIDTH, Scene, clip_matrix

SMOOTH = 4          # samples to a pixel
SRGB8, SRGB8_ALPHA8 = 0x8C41, 0x8C43  # colour pictures: the card makes them linear when it reads them
VERTEX = """
#version 330
uniform mat4 view;
in vec3 point; in vec2 at; in vec2 light_at; in vec3 light;
out vec2 v_at; out vec2 v_light_at; out vec3 v_light;
void main() { v_at = at; v_light_at = light_at; v_light = light; gl_Position = view * vec4(point, 1.0); }
"""
FRAGMENT = """
#version 330
uniform sampler2D picture; uniform sampler2D light_picture;
uniform vec3 paint; uniform float most; uniform float shoulder; uniform int mode; uniform bool plain; uniform bool holes;
in vec2 v_at; in vec2 v_light_at; in vec3 v_light;
out vec4 colour;
%s
void main() {
  vec4 own = plain ? vec4(1.0) : texture(picture, v_at);
  if (holes && own.a < 0.5) discard;
  vec3 seen = own.rgb;
  if (mode == 1) seen = litColour(own.rgb * paint, texture(light_picture, v_light_at).rgb, most, shoulder);
  if (mode == 2) seen = litColour(own.rgb * paint, v_light, most, shoulder);
  colour = vec4(onScreen(seen), 1.0);
}
"""


@contextlib.contextmanager
def _quiet():
    """Mesa writes a line to the terminal about each card that is not its own, past Python and with no way to turn it off."""
    sys.stderr.flush()
    kept, nowhere = os.dup(2), os.open(os.devnull, os.O_WRONLY)
    try:
        os.dup2(nowhere, 2)
        yield
    finally:
        os.dup2(kept, 2)
        os.close(kept), os.close(nowhere)


def _context():
    import moderngl

    if sys.platform != "linux":
        return moderngl.create_context(standalone=True, require=330)
    kept, why = None, None
    for device in (1, 2, 3, 0):  # a card with a driver of its own, NVIDIA's, comes first in EGL's list: ask it last
        try:
            found = moderngl.create_context(standalone=True, require=330, backend="egl", device_index=device)  # needs no screen
        except Exception as exc:
            why = exc
            continue
        name = found.info["GL_RENDERER"].lower()
        if not any(word in name for word in ("nvidia", "llvmpipe", "softpipe")):
            if kept is not None:
                kept.release()
            return found
        if kept is None or "nvidia" in name:
            if kept is not None:
                kept.release()
            kept = found
        else:
            found.release()
    if kept is None:
        raise why
    return kept


class Renderer:
    def __init__(self, scene: Scene | None = None):
        import moderngl
        import numpy as np

        scene = scene or Scene()
        with _quiet():
            self.gl = _context()
        try:
            self.on = self.gl.info["GL_RENDERER"]
            self.gl.enable(moderngl.DEPTH_TEST)
            self._program = self.gl.program(vertex_shader=VERTEX, fragment_shader=FRAGMENT % SHADE.read_text(encoding="utf-8"))
            self._set("picture", 0), self._set("light_picture", 1), self._set("shoulder", scene.shoulder)
            samples = min(SMOOTH, self.gl.max_samples)
            self._drawn = self.gl.framebuffer([self.gl.renderbuffer((WIDTH, HEIGHT), 3, samples=samples)],
                                              self.gl.depth_renderbuffer((WIDTH, HEIGHT), samples=samples))
            self._plain = self.gl.framebuffer([self.gl.renderbuffer((WIDTH, HEIGHT), 3)])
            lights = {p.light_picture for p in scene.parts}
            repeated = {p.picture for p in scene.parts if p.mode != "baked"}
            self._pictures = {i: self._texture(scene.image(i), colour=i not in lights, repeat=i in repeated)
                              for i in {p.picture for p in scene.parts} | lights if i is not None}
            self._parts = []
            for part in scene.parts:
                n = len(part.points)
                data = np.concatenate([part.points, part.uv, np.zeros((n, 2)) if part.light_uv is None else part.light_uv,
                                       np.ones((n, 3)) if part.light is None else part.light], 1).astype("f4")
                mesh = self.gl.vertex_array(self._program, [(self.gl.buffer(data.tobytes()), "3f 2f 2f 3f", "point", "at", "light_at", "light")],
                                            self.gl.buffer(part.corners.tobytes()))
                self._parts.append((part, mesh))
        except Exception:
            self.gl.release()
            raise

    def _set(self, name: str, value):
        if name in self._program:
            self._program[name].value = value

    def _texture(self, image, *, colour: bool, repeat: bool):
        clear = image.mode == "RGBA"
        image = image.convert("RGBA" if clear else "RGB")
        kind = {"internal_format": SRGB8_ALPHA8 if clear else SRGB8} if colour else {}
        texture = self.gl.texture(image.size, 4 if clear else 3, image.tobytes(), alignment=1, **kind)
        texture.build_mipmaps()
        texture.anisotropy = min(8.0, self.gl.max_anisotropy)
        texture.repeat_x = texture.repeat_y = repeat
        return texture

    def view(self, x: float, y: float, z: float, yaw_deg: float):
        """The picture (PIL) from x forward and y right of the takeoff point, z up, in metres."""
        import moderngl
        from PIL import Image

        self._drawn.use()
        self._drawn.clear(0.8, 0.86, 0.9, depth=1.0)
        self._program["view"].write(clip_matrix(x, y, z, yaw_deg).T.astype("f4").tobytes())
        for part, mesh in self._parts:
            (self.gl.disable if part.both_sides else self.gl.enable)(moderngl.CULL_FACE)
            self._set("mode", {"baked": 0, "lit": 1, "leaf": 2}[part.mode])
            self._set("paint", part.paint), self._set("most", part.most)
            self._set("plain", part.picture is None), self._set("holes", part.holes)
            if part.picture is not None:
                self._pictures[part.picture].use(0)
            if part.light_picture is not None:
                self._pictures[part.light_picture].use(1)
            mesh.render()
        self.gl.copy_framebuffer(self._plain, self._drawn)
        return Image.frombytes("RGB", (WIDTH, HEIGHT), self._plain.read(components=3, alignment=1)).transpose(Image.Transpose.FLIP_TOP_BOTTOM)

    def close(self):
        self.gl.release()
