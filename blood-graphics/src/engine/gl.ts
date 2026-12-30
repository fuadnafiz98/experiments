export type GL = WebGL2RenderingContext
type Value = number | boolean | readonly number[] | Float32Array

export class Program {
  private program!: WebGLProgram
  private shaders: WebGLShader[] = []
  begun = false
  private places = new Map<string, WebGLUniformLocation | null>()
  private checked = false

  constructor(private gl: GL, private parallel: KHR_parallel_shader_compile | null, private vertex: string, private fragment: string) {}

  /** Starts to compile. The driver may finish it later, on another thread. */
  prepare() {
    if (this.begun) return
    this.begun = true
    const { gl, vertex, fragment } = this
    this.program = gl.createProgram()
    this.shaders = [
      [gl.VERTEX_SHADER, vertex] as const,
      [gl.FRAGMENT_SHADER, fragment] as const,
    ].map(([type, source]) => {
      const shader = gl.createShader(type)!
      gl.shaderSource(shader, source)
      gl.compileShader(shader)
      gl.attachShader(this.program, shader)
      return shader
    })
    gl.linkProgram(this.program)
  }

  get ready() {
    this.prepare()
    if (this.checked || !this.parallel) return true
    return this.gl.getProgramParameter(this.program, this.parallel.COMPLETION_STATUS_KHR) as boolean
  }

  use(values: Record<string, Value> = {}) {
    const { gl } = this
    this.prepare()
    if (!this.checked) {
      this.checked = true
      if (!gl.getProgramParameter(this.program, gl.LINK_STATUS)) {
        const log = this.shaders.map((shader) => gl.getShaderInfoLog(shader)).join("\n")
        throw new Error(gl.getProgramInfoLog(this.program) + "\n" + log)
      }
    }
    gl.useProgram(this.program)
    for (const name in values) this.set(name, values[name])
    return this
  }

  private set(name: string, value: Value) {
    const { gl } = this
    let place = this.places.get(name)
    if (place === undefined) {
      place = gl.getUniformLocation(this.program, name)
      this.places.set(name, place)
    }
    if (!place) return
    if (typeof value === "number") gl.uniform1f(place, value)
    else if (typeof value === "boolean") gl.uniform1f(place, value ? 1 : 0)
    else if (value.length === 2) gl.uniform2fv(place, value)
    else if (value.length === 3) gl.uniform3fv(place, value)
    else if (value.length === 16 && value instanceof Float32Array) gl.uniformMatrix4fv(place, false, value)
    else gl.uniform4fv(place, value)
  }

  texture(name: string, unit: number, texture: WebGLTexture) {
    return this.sampler(name, unit, this.gl.TEXTURE_2D, texture)
  }

  volume(name: string, unit: number, texture: WebGLTexture) {
    return this.sampler(name, unit, this.gl.TEXTURE_3D, texture)
  }

  private sampler(name: string, unit: number, kind: number, texture: WebGLTexture) {
    const { gl } = this
    gl.activeTexture(gl.TEXTURE0 + unit)
    gl.bindTexture(kind, texture)
    let place = this.places.get(name)
    if (place === undefined) {
      place = gl.getUniformLocation(this.program, name)
      this.places.set(name, place)
    }
    gl.uniform1i(place, unit)
    return this
  }
}

export type Target = { texture: WebGLTexture; frame: WebGLFramebuffer; open: WebGLFramebuffer; width: number; height: number; dispose: () => void }
export type Smooth = Target & { settle: () => void }

export class Device {
  parallel: KHR_parallel_shader_compile | null
  hdr: boolean
  private empty: WebGLVertexArrayObject

  constructor(public gl: GL) {
    this.parallel = gl.getExtension("KHR_parallel_shader_compile")
    this.hdr = !!gl.getExtension("EXT_color_buffer_float") || !!gl.getExtension("EXT_color_buffer_half_float")
    this.empty = gl.createVertexArray()
    gl.pixelStorei(gl.UNPACK_ALIGNMENT, 1)
  }

  program(vertex: string, fragment: string) {
    return new Program(this.gl, this.parallel, vertex, fragment)
  }

  texture(width: number, height: number, format: number, filter: number, wrap: number = this.gl.CLAMP_TO_EDGE) {
    const { gl } = this
    const texture = gl.createTexture()
    gl.activeTexture(gl.TEXTURE0)
    gl.bindTexture(gl.TEXTURE_2D, texture)
    gl.texStorage2D(gl.TEXTURE_2D, 1, format, width, height)
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, filter)
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, filter)
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, wrap)
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, wrap)
    return texture
  }

  upload(texture: WebGLTexture, width: number, height: number, format: number, type: number, data: ArrayBufferView) {
    const { gl } = this
    gl.activeTexture(gl.TEXTURE0)
    gl.bindTexture(gl.TEXTURE_2D, texture)
    gl.texSubImage2D(gl.TEXTURE_2D, 0, 0, 0, width, height, format, type, data)
  }

  /** A picture to draw on. `screen` gives it the range of a screen instead of that of light. */
  target(width: number, height: number, alpha: boolean, depth?: WebGLTexture, screen = false): Target {
    const { gl } = this
    const format = this.hdr && !screen ? (alpha ? gl.RGBA16F : gl.R11F_G11F_B10F) : gl.RGBA8
    const texture = this.texture(width, height, format, gl.LINEAR)
    const attach = () => {
      const frame = gl.createFramebuffer()
      gl.bindFramebuffer(gl.FRAMEBUFFER, frame)
      gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, texture, 0)
      return frame
    }
    const open = attach()
    const frame = depth ? attach() : open
    if (depth) gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.DEPTH_ATTACHMENT, gl.TEXTURE_2D, depth, 0)
    gl.clearColor(0, 0, 0, 0)
    gl.clear(gl.COLOR_BUFFER_BIT)
    return {
      texture, frame, open, width, height,
      dispose: () => {
        gl.deleteTexture(texture)
        gl.deleteFramebuffer(frame)
        gl.deleteFramebuffer(open)
      },
    }
  }

  /** A target that takes several samples per pixel at the edges of shapes. `settle` writes them to `into` and its depth. */
  smooth(into: Target, samples: number): Smooth | null {
    const { gl } = this
    const format = this.hdr ? gl.RGBA16F : gl.RGBA8
    const most = gl.getInternalformatParameter(gl.RENDERBUFFER, format, gl.SAMPLES) as Int32Array | null
    if (!most?.length || most[0] < 2) return null
    const { width, height } = into
    const frame = gl.createFramebuffer()
    gl.bindFramebuffer(gl.FRAMEBUFFER, frame)
    const buffers = [[format, gl.COLOR_ATTACHMENT0], [gl.DEPTH_COMPONENT24, gl.DEPTH_ATTACHMENT]].map(([kind, place]) => {
      const buffer = gl.createRenderbuffer()
      gl.bindRenderbuffer(gl.RENDERBUFFER, buffer)
      gl.renderbufferStorageMultisample(gl.RENDERBUFFER, Math.min(samples, most[0]), kind, width, height)
      gl.framebufferRenderbuffer(gl.FRAMEBUFFER, place, gl.RENDERBUFFER, buffer)
      return buffer
    })
    const dispose = () => {
      for (const buffer of buffers) gl.deleteRenderbuffer(buffer)
      gl.deleteFramebuffer(frame)
    }
    if (gl.checkFramebufferStatus(gl.FRAMEBUFFER) !== gl.FRAMEBUFFER_COMPLETE) {
      dispose()
      return null
    }
    return {
      ...into, frame, dispose,
      settle: () => {
        gl.bindFramebuffer(gl.READ_FRAMEBUFFER, frame)
        gl.bindFramebuffer(gl.DRAW_FRAMEBUFFER, into.frame)
        gl.blitFramebuffer(0, 0, width, height, 0, 0, width, height, gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT, gl.NEAREST)
        gl.invalidateFramebuffer(gl.READ_FRAMEBUFFER, [gl.COLOR_ATTACHMENT0, gl.DEPTH_ATTACHMENT])
      },
    }
  }

  /** A buffer of floats that changes often, split into attributes of the given sizes. */
  stream(sizes: number[], each = 0) {
    const { gl } = this
    const array = gl.createVertexArray()
    const buffer = gl.createBuffer()
    const stride = sizes.reduce((sum, size) => sum + size, 0) * 4
    gl.bindVertexArray(array)
    gl.bindBuffer(gl.ARRAY_BUFFER, buffer)
    let offset = 0
    sizes.forEach((size, i) => {
      gl.enableVertexAttribArray(i)
      gl.vertexAttribPointer(i, size, gl.FLOAT, false, stride, offset)
      gl.vertexAttribDivisor(i, each)
      offset += size * 4
    })
    gl.bindVertexArray(this.empty)
    return {
      index: (order: Uint32Array) => {
        gl.bindVertexArray(array)
        gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, gl.createBuffer())
        gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, order, gl.STATIC_DRAW)
        gl.bindVertexArray(this.empty)
      },
      write: (values: Float32Array, once = false) => {
        gl.bindBuffer(gl.ARRAY_BUFFER, buffer)
        gl.bufferData(gl.ARRAY_BUFFER, values, once ? gl.STATIC_DRAW : gl.STREAM_DRAW)
      },
      bind: () => gl.bindVertexArray(array),
    }
  }

  fill() {
    const { gl } = this
    gl.bindVertexArray(this.empty)
    gl.drawArrays(gl.TRIANGLES, 0, 3)
  }

  bare() {
    this.gl.bindVertexArray(this.empty)
  }
}
