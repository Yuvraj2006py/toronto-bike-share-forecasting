import type { CustomLayerInterface, CustomRenderMethodInput, Map as MlMap } from 'maplibre-gl'
import type { Flow } from '../lib/arcs'
import { FLOATS_PER_VERTEX, arcVertices } from '../lib/arcs'

/*
  The ride flows: a MapLibre custom layer that draws each connection as a ribbon arcing over the
  city, with depth, so arcs pass behind and in front of the towers. A brighter pulse runs from the
  start of each arc to its end (the direction people ride); with Reduce Motion the arcs stay still.
  Mercator only (the map never uses the globe), so the plain projection matrix is enough.
*/

export const FLOW_LAYER = 'ride-flows'

const VERT = `#version 300 es
uniform mat4 u_matrix;
in vec3 a_pos;
in float a_u;
in float a_seed;
in float a_strength;
out float v_u;
out float v_seed;
out float v_strength;
void main() {
  gl_Position = u_matrix * vec4(a_pos, 1.0);
  v_u = a_u;
  v_seed = a_seed;
  v_strength = a_strength;
}`

const FRAG = `#version 300 es
precision highp float;
uniform float u_time;
uniform float u_motion;
uniform vec3 u_color;
in float v_u;
in float v_seed;
in float v_strength;
out vec4 frag;
void main() {
  float base = 0.28 + 0.4 * v_strength;
  float p = fract(v_u * 1.5 - u_time * 0.32 + v_seed);
  float pulse = smoothstep(0.0, 0.1, p) * (1.0 - smoothstep(0.1, 0.32, p)) * u_motion;
  float a = base + 0.75 * pulse;
  a *= smoothstep(0.0, 0.05, v_u) * (1.0 - smoothstep(0.95, 1.0, v_u)); // rise softly out of the ground
  frag = vec4(u_color * a, a); // premultiplied alpha
}`

function compile(gl: WebGL2RenderingContext, type: number, src: string): WebGLShader {
  const s = gl.createShader(type)!
  gl.shaderSource(s, src)
  gl.compileShader(s)
  if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error(`flow shader: ${gl.getShaderInfoLog(s)}`)
  return s
}

const hexToRgb = (hex: string): [number, number, number] => {
  const n = Number.parseInt(hex.slice(1), 16)
  return [((n >> 16) & 255) / 255, ((n >> 8) & 255) / 255, (n & 255) / 255]
}

export class FlowLayer implements CustomLayerInterface {
  readonly id = FLOW_LAYER
  readonly type = 'custom' as const
  readonly renderingMode = '3d' as const
  private map: MlMap | null = null
  private gl: WebGL2RenderingContext | null = null
  private program: WebGLProgram | null = null
  private buffer: WebGLBuffer | null = null
  private data: Float32Array<ArrayBufferLike> = new Float32Array(0)
  private count = 0
  private color: [number, number, number] = [0.95, 0.94, 0.9]
  private motion = true
  private readonly t0 = performance.now()
  private loc: Record<string, number | WebGLUniformLocation | null> = {}

  setFlows(flows: Flow[]) {
    this.data = arcVertices(flows)
    this.count = this.data.length / FLOATS_PER_VERTEX
    this.upload()
    this.map?.triggerRepaint()
  }

  setColor(hex: string) {
    this.color = hexToRgb(hex)
    this.map?.triggerRepaint()
  }

  setMotion(on: boolean) {
    this.motion = on
    this.map?.triggerRepaint()
  }

  onAdd(map: MlMap, gl: WebGL2RenderingContext) {
    this.map = map
    this.gl = gl
    const p = gl.createProgram()!
    gl.attachShader(p, compile(gl, gl.VERTEX_SHADER, VERT))
    gl.attachShader(p, compile(gl, gl.FRAGMENT_SHADER, FRAG))
    gl.linkProgram(p)
    if (!gl.getProgramParameter(p, gl.LINK_STATUS)) throw new Error(`flow program: ${gl.getProgramInfoLog(p)}`)
    this.program = p
    for (const a of ['a_pos', 'a_u', 'a_seed', 'a_strength']) this.loc[a] = gl.getAttribLocation(p, a)
    for (const u of ['u_matrix', 'u_time', 'u_motion', 'u_color']) this.loc[u] = gl.getUniformLocation(p, u)
    this.buffer = gl.createBuffer()
    this.upload()
  }

  private upload() {
    const gl = this.gl
    if (!gl || !this.buffer) return
    gl.bindBuffer(gl.ARRAY_BUFFER, this.buffer)
    gl.bufferData(gl.ARRAY_BUFFER, this.data, gl.STATIC_DRAW)
  }

  render(gl: WebGL2RenderingContext, args: CustomRenderMethodInput) {
    if (!this.count || !this.program || !this.buffer) return
    gl.useProgram(this.program)
    gl.uniformMatrix4fv(this.loc.u_matrix as WebGLUniformLocation, false, new Float32Array(args.defaultProjectionData.mainMatrix))
    gl.uniform1f(this.loc.u_time as WebGLUniformLocation, (performance.now() - this.t0) / 1000)
    gl.uniform1f(this.loc.u_motion as WebGLUniformLocation, this.motion ? 1 : 0)
    gl.uniform3fv(this.loc.u_color as WebGLUniformLocation, this.color)
    gl.bindBuffer(gl.ARRAY_BUFFER, this.buffer)
    const stride = FLOATS_PER_VERTEX * 4
    const attr = (name: string, size: number, offset: number) => {
      const i = this.loc[name] as number
      if (i < 0) return
      gl.enableVertexAttribArray(i)
      gl.vertexAttribPointer(i, size, gl.FLOAT, false, stride, offset * 4)
    }
    attr('a_pos', 3, 0)
    attr('a_u', 1, 3)
    attr('a_seed', 1, 4)
    attr('a_strength', 1, 5)
    gl.enable(gl.BLEND)
    gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA)
    gl.enable(gl.DEPTH_TEST)
    gl.depthFunc(gl.LEQUAL)
    gl.depthMask(false) // translucent: test against the towers, don't hide what's behind
    gl.disable(gl.CULL_FACE)
    gl.drawArrays(gl.TRIANGLES, 0, this.count)
    gl.depthMask(true)
    if (this.motion) this.map?.triggerRepaint() // keep the pulses moving while there are arcs
  }

  onRemove(_map: MlMap, gl: WebGL2RenderingContext) {
    if (this.buffer) gl.deleteBuffer(this.buffer)
    if (this.program) gl.deleteProgram(this.program)
    this.buffer = null
    this.program = null
    this.gl = null
    this.map = null
  }
}
