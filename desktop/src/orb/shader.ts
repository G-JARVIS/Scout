/**
 * The orb's light, on the graphics chip (T3.33).
 *
 * One square and one short program: no textures, no geometry and no library. The
 * surface is three sines folded into each other, which costs far less than noise
 * and looks as soft at this size.
 */

import type { Drawn } from "./motion";

const VERTEX = `
attribute vec2 corner;
varying vec2 at;
void main() { at = corner; gl_Position = vec4(corner, 0.0, 1.0); }
`;

const FRAGMENT = `
precision highp float;
varying vec2 at;
uniform float size, bright, hue, amber, grey, ring, level, turned, breath, pixel;

const float TAU = 6.2831853;

float folds(vec3 p) {
  float t = turned * TAU;
  p += 0.6 * sin(p.yzx * 1.7 + t);
  p += 0.4 * sin(p.zxy * 2.3 - t * 0.7);
  return 0.5 + 0.5 * sin(p.x * 1.6 + p.y * 1.3 + p.z + t * 0.4);
}

void main() {
  float away = length(at);
  float angle = atan(at.y, at.x);
  float t = turned * TAU;

  // The edge gives a little where the voice is loud.
  float give = level * 0.028 * (sin(angle * 3.0 + t * 5.0) + sin(angle * 2.0 - t * 4.0));
  float radius = 0.52 * size + 0.018 * sin(breath) + 0.13 * level + give;
  float in_it = away / radius;

  vec3 blue = vec3(0.145, 0.388, 0.922);
  vec3 violet = vec3(0.486, 0.227, 0.929);
  float shine = bright * (1.0 + 0.10 * sin(breath) + 0.10 * level);

  vec3 normal = vec3(at / radius, sqrt(max(0.0, 1.0 - in_it * in_it)));
  float fold = folds(normal * 1.4);
  float mixed = clamp(fold + (hue - 0.5) * 1.2, 0.0, 1.0);
  vec3 body = mix(blue, violet, mixed);
  body += 0.35 * pow(fold, 3.0) * vec3(0.55, 0.7, 1.0);

  vec3 question = mix(vec3(0.85, 0.47, 0.05), vec3(1.0, 0.76, 0.35), normal.z * 0.6 + normal.y * 0.4);
  body = mix(body, question, amber);
  float luma = dot(body, vec3(0.3, 0.55, 0.15));
  body = mix(body, vec3(0.30 + 0.25 * luma), grey);

  // Lit from above, darker towards the middle, and bright at the rim, like glass.
  float rim = pow(1.0 - normal.z, 2.4);
  float above = 0.5 + 0.5 * dot(normal, normalize(vec3(-0.35, 0.75, 0.55)));
  vec3 colour = body * (0.42 + 0.62 * above) + body * rim * 0.9;
  float spark = pow(max(0.0, dot(normal, normalize(vec3(-0.4, 0.62, 0.68)))), 28.0);
  colour += spark * 0.30 * (1.0 - 0.5 * grey);

  // Light that goes round the edge while something is being done.
  float along = fract((angle / TAU) - turned * 2.2);
  colour += ring * pow(along, 4.0) * (1.0 - smoothstep(0.90, 1.0, along)) * 1.6 * smoothstep(0.80, 0.97, in_it) * vec3(0.75, 0.88, 1.0);

  float cover = 1.0 - smoothstep(radius - pixel * 1.5, radius, away);
  float glow = exp(-max(0.0, away - radius) * 9.0) * (1.0 - cover);
  glow *= smoothstep(1.0, 0.72, away) * (0.30 + 0.35 * level) * shine * (1.0 - grey);

  // A little noise, so that the glow has no steps in it.
  float grain = fract(sin(dot(gl_FragCoord.xy, vec2(12.9898, 78.233))) * 43758.5453) - 0.5;
  vec3 light = colour * shine * cover + body * glow + grain / 255.0 * glow;
  float solid = cover * mix(0.86, 1.0, max(amber, bright * 0.9)) + glow;
  gl_FragColor = vec4(min(light, vec3(solid)), solid);
}
`;

const NUMBERS = [
  "size",
  "bright",
  "hue",
  "amber",
  "grey",
  "ring",
  "level",
  "turned",
  "breath",
] as const satisfies readonly (keyof Drawn)[];

/** What draws it, or null when this computer has no WebGL to draw it with. */
export function painter(canvas: HTMLCanvasElement): ((orb: Drawn) => void) | null {
  const gl = canvas.getContext("webgl", {
    alpha: true,
    premultipliedAlpha: true,
    antialias: false,
    depth: false,
    stencil: false,
    powerPreference: "low-power",
  });
  if (gl === null) return null;
  const program = link(gl);
  if (program === null) return null;

  gl.useProgram(program);
  gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer());
  // One triangle that covers the square: half the edges of two.
  gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW);
  const corner = gl.getAttribLocation(program, "corner");
  gl.enableVertexAttribArray(corner);
  gl.vertexAttribPointer(corner, 2, gl.FLOAT, false, 0, 0);
  const at = Object.fromEntries(
    [...NUMBERS, "pixel"].map((name) => [name, gl.getUniformLocation(program, name)]),
  );

  return (orb) => {
    const side = Math.round(canvas.clientWidth * window.devicePixelRatio);
    if (canvas.width !== side) {
      canvas.width = side;
      canvas.height = side;
    }
    gl.viewport(0, 0, side, side);
    gl.uniform1f(at["pixel"] ?? null, 2 / Math.max(side, 1));
    for (const name of NUMBERS) gl.uniform1f(at[name] ?? null, orb[name]);
    gl.drawArrays(gl.TRIANGLES, 0, 3);
  };
}

function link(gl: WebGLRenderingContext): WebGLProgram | null {
  const program = gl.createProgram();
  for (const [kind, source] of [
    [gl.VERTEX_SHADER, VERTEX],
    [gl.FRAGMENT_SHADER, FRAGMENT],
  ] as const) {
    const shader = gl.createShader(kind);
    if (shader === null) return null;
    gl.shaderSource(shader, source);
    gl.compileShader(shader);
    gl.attachShader(program, shader);
  }
  gl.linkProgram(program);
  return gl.getProgramParameter(program, gl.LINK_STATUS) === true ? program : null;
}
