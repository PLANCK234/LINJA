import type { Character } from "./components/PetGirl";
import { layerBox, RIGS, type LayerName, type Puppet } from "./petRig";

/* Draws puppets (petRig.ts) with WebGL: textured meshes, nothing else. Browsers allow only a
 * few WebGL contexts, so one hidden canvas draws for every puppet on the page and the result
 * is copied onto each one's own canvas. */

export type Face = "open" | "closed" | "happy";

/** The part of the 200 x 220 space a puppet's canvas covers, with room for jumps and raised arms. */
export const VIEW = { x: -50, y: -70, w: 300, h: 296 };

const PICTURES = import.meta.glob<string>("./assets/pet/*.webp", { eager: true, query: "?url", import: "default" });

function pictureUrl(c: Character, name: string): string {
  return PICTURES[`./assets/pet/${c}-${name}.webp`] ?? "";
}

const VERTEX = `
attribute vec2 pos; attribute vec2 uv; uniform vec4 view; varying vec2 v;
void main() { v = uv; gl_Position = vec4((pos - view.xy) * view.zw, 0.0, 1.0); }`;
const FRAGMENT = `
precision mediump float; varying vec2 v; uniform sampler2D pic;
void main() { gl_FragColor = texture2D(pic, v, -0.6); }`;

const CELL = 34; // mesh cells, in picture pixels

type Mesh = { rest: Float32Array; moved: Float32Array; uv: WebGLBuffer; pos: WebGLBuffer; idx: WebGLBuffer; n: number };

class Renderer {
  readonly canvas: HTMLCanvasElement;
  private gl: WebGLRenderingContext | WebGL2RenderingContext;
  private mipmaps: boolean;
  private view: WebGLUniformLocation | null;
  private aPos: number;
  private aUv: number;
  private meshes = new Map<string, Mesh>();
  private textures = new Map<string, WebGLTexture>();
  private loading = new Set<string>();
  private waiting = new Set<() => void>();

  constructor() {
    this.canvas = document.createElement("canvas");
    const how: WebGLContextAttributes = { alpha: true, premultipliedAlpha: true, antialias: true };
    // WebGL 2 for mipmaps of pictures of any size: without them fine lines shimmer.
    const gl2 = this.canvas.getContext("webgl2", how) as WebGL2RenderingContext | null;
    const gl = gl2 ?? (this.canvas.getContext("webgl", how) as WebGLRenderingContext | null);
    if (!gl) throw new Error("no WebGL");
    this.gl = gl;
    this.mipmaps = gl2 !== null;
    const shader = (type: number, src: string): WebGLShader => {
      const s = gl.createShader(type)!;
      gl.shaderSource(s, src);
      gl.compileShader(s);
      return s;
    };
    const program = gl.createProgram()!;
    gl.attachShader(program, shader(gl.VERTEX_SHADER, VERTEX));
    gl.attachShader(program, shader(gl.FRAGMENT_SHADER, FRAGMENT));
    gl.linkProgram(program);
    gl.useProgram(program);
    this.view = gl.getUniformLocation(program, "view");
    this.aPos = gl.getAttribLocation(program, "pos");
    this.aUv = gl.getAttribLocation(program, "uv");
    gl.enableVertexAttribArray(this.aPos);
    gl.enableVertexAttribArray(this.aUv);
    gl.enable(gl.BLEND);
    gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
    gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, true);
  }

  /** All pictures of a character; ``then`` is called whenever one arrives. */
  load(c: Character, then: () => void): () => void {
    this.waiting.add(then);
    for (const name of [...RIGS[c].order, "head-closed", "head-happy"]) {
      const url = pictureUrl(c, name);
      const key = `${c}/${name}`;
      if (!url || this.loading.has(key)) continue;
      this.loading.add(key);
      const img = new Image();
      img.onload = () => {
        const gl = this.gl;
        const tex = gl.createTexture()!;
        gl.bindTexture(gl.TEXTURE_2D, tex);
        gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, img);
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, this.mipmaps ? gl.LINEAR_MIPMAP_LINEAR : gl.LINEAR);
        if (this.mipmaps) gl.generateMipmap(gl.TEXTURE_2D);
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
        this.textures.set(key, tex);
        this.waiting.forEach((fn) => fn());
      };
      img.src = url;
    }
    return () => this.waiting.delete(then);
  }

  private mesh(c: Character, layer: LayerName): Mesh {
    const key = `${c}/${layer}`;
    const known = this.meshes.get(key);
    if (known) return known;
    const [x0, y0, x1, y1] = layerBox(c, layer);
    const nx = Math.max(2, Math.ceil((x1 - x0) / CELL));
    const ny = Math.max(2, Math.ceil((y1 - y0) / CELL));
    const rest = new Float32Array((nx + 1) * (ny + 1) * 2);
    const uv = new Float32Array(rest.length);
    for (let j = 0, k = 0; j <= ny; j++)
      for (let i = 0; i <= nx; i++, k += 2) {
        rest[k] = x0 + ((x1 - x0) * i) / nx;
        rest[k + 1] = y0 + ((y1 - y0) * j) / ny;
        uv[k] = i / nx;
        uv[k + 1] = j / ny;
      }
    const idx = new Uint16Array(nx * ny * 6);
    for (let j = 0, k = 0; j < ny; j++)
      for (let i = 0; i < nx; i++) {
        const a = j * (nx + 1) + i;
        for (const v of [a, a + 1, a + nx + 1, a + 1, a + nx + 2, a + nx + 1]) idx[k++] = v;
      }
    const gl = this.gl;
    const buffer = (target: number, data: Float32Array | Uint16Array): WebGLBuffer => {
      const b = gl.createBuffer()!;
      gl.bindBuffer(target, b);
      gl.bufferData(target, data, gl.STATIC_DRAW);
      return b;
    };
    const made: Mesh = {
      rest,
      moved: new Float32Array(rest.length),
      uv: buffer(gl.ARRAY_BUFFER, uv),
      pos: gl.createBuffer()!,
      idx: buffer(gl.ELEMENT_ARRAY_BUFFER, idx),
      n: idx.length,
    };
    this.meshes.set(key, made);
    return made;
  }

  /** Draw one puppet and copy it onto ``out``. */
  draw(puppet: Puppet, face: Face, t: number, out: CanvasRenderingContext2D): void {
    const { width, height } = out.canvas;
    const gl = this.gl;
    if (this.canvas.width < width) this.canvas.width = width;
    if (this.canvas.height < height) this.canvas.height = height;
    gl.viewport(0, this.canvas.height - height, width, height);
    gl.clearColor(0, 0, 0, 0);
    gl.clear(gl.COLOR_BUFFER_BIT);
    const c = puppet.character;
    const r = RIGS[c];
    // Picture pixels to clip space, through the 200 x 220 space.
    const cx = (VIEW.x + VIEW.w / 2 - r.x) / r.unit;
    const cy = (VIEW.y + VIEW.h / 2 - r.y) / r.unit;
    gl.uniform4f(this.view, cx, cy, (2 * r.unit) / VIEW.w, (-2 * r.unit) / VIEW.h);
    for (const layer of r.order) {
      const tex = this.textures.get(`${c}/${layer === "head" && face !== "open" ? `head-${face}` : layer}`) ?? this.textures.get(`${c}/${layer}`);
      if (!tex) continue;
      const m = this.mesh(c, layer);
      puppet.deform(layer, m.rest, m.moved, t);
      gl.bindTexture(gl.TEXTURE_2D, tex);
      gl.bindBuffer(gl.ARRAY_BUFFER, m.pos);
      gl.bufferData(gl.ARRAY_BUFFER, m.moved, gl.DYNAMIC_DRAW);
      gl.vertexAttribPointer(this.aPos, 2, gl.FLOAT, false, 0, 0);
      gl.bindBuffer(gl.ARRAY_BUFFER, m.uv);
      gl.vertexAttribPointer(this.aUv, 2, gl.FLOAT, false, 0, 0);
      gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, m.idx);
      gl.drawElements(gl.TRIANGLES, m.n, gl.UNSIGNED_SHORT, 0);
    }
    out.clearRect(0, 0, width, height);
    out.drawImage(this.canvas, 0, 0, width, height, 0, 0, width, height);
  }
}

let shared: Renderer | null | undefined;

/** The page's renderer, or null where WebGL is not available (a still picture is shown then). */
export function renderer(): Renderer | null {
  if (shared === undefined) {
    try {
      shared = new Renderer();
    } catch {
      shared = null;
    }
  }
  return shared;
}

export function stillPictures(c: Character, face: Face): { url: string; box: [number, number, number, number] }[] {
  return RIGS[c].order.map((layer) => ({
    url: pictureUrl(c, layer === "head" && face !== "open" ? `head-${face}` : layer),
    box: layerBox(c, layer),
  }));
}
