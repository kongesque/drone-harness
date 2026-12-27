// How a surface of the room looks. The server (render.py) and the web page (room/roomScene.ts) both use this file,
// so that the drone's camera and the 3D view show the same room. All light is baked: nothing here depends on lamps.
// `paint`: the surface's own colour, linear. `light`: the light on it, as saved: the square root of a part of `most`.

vec3 toneOf(vec3 x, float shoulder) {
  // As it is up to the shoulder, then bending towards white, so that sunlit places never burn out.
  return mix(x, shoulder + (1.0 - shoulder) * tanh((x - shoulder) / (1.0 - shoulder)), step(shoulder, x));
}

vec3 litColour(vec3 paint, vec3 light, float most, float shoulder) {
  return toneOf(paint * light * light * most, shoulder);
}

vec3 onScreen(vec3 x) {
  return mix(x * 12.92, 1.055 * pow(max(x, 0.0), vec3(1.0 / 2.4)) - 0.055, step(0.0031308, x));
}
