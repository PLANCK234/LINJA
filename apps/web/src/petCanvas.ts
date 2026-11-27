import type { Character } from "./components/PetGirl";
import type { HandShape } from "./petMotions";
import { CASTS, layerBox, layerPicture, RIGS, type Form, type Item, type LayerName, type Puppet } from "./petRig";

/* Draws puppets (petRig.ts): textured surfaces seen through a camera, under a light, with soft
 * shadows of what is in front on what is behind. Three ways, the best one the
 * computer offers (DESIGN §6 跨系统): WebGL 2, WebGL 1, or plain 2D canvas with a coarser mesh.
 * Browsers allow only a few WebGL contexts, so one hidden canvas draws for every puppet on the
 * page and the result is copied onto each one's own canvas. */

/** The part of the 200 x 220 space a puppet's canvas covers, with room for jumps and flips. */
export const VIEW = { x: -60, y: -80, w: 320, h: 306 };

const PICTURES = import.meta.glob<string>("./assets/pet/*.webp", { eager: true, query: "?url", import: "default" });

function pictureUrl(c: Character, name: string): string {
  return PICTURES[`./assets/pet/${c}-${name}.webp`] ?? "";
}

/** The picture a layer shows now. */
function pictureOf(puppet: Puppet, { layer, back }: Item): string {
  if (back && BACKS.has(layer)) return `${layerPicture(layer)}-back`;
  if (layer === "head") {
    const face = puppet.face();
    return face === "open" ? "head" : `head-${face}`;
  }
  if (layer === "handL") return `hand-${puppet.hand("L").shape}`;
  if (layer === "handR") return `hand-${puppet.hand("R").shape}`;
  return layerPicture(layer);
}

/** Layers with a picture of their other side (art/pet/tools/back.py). */
const BACKS = new Set<LayerName>(["head", "body", "hat", "beret"]);

function allPictures(c: Character): string[] {
  const layers = RIGS[c].order.filter((l) => !l.startsWith("hand")).map(layerPicture);
  const hands = RIGS[c].handShapes.map((h: HandShape) => `hand-${h}`);
  return [...new Set([...layers, "head-closed", "head-happy", "head-wink", "head-back", ...(c === "tide" ? ["hat-back"] : ["beret-back", "body-back"]), ...hands])];
}

/** Layers not drawn just now: hands that are in their sleeves, a mouth replaced by another. */
function skipped(puppet: Puppet, layer: LayerName): boolean {
  if (puppet.shown(layer) < 0.01) return true;
  if (layer === "mouth") return (puppet.frame.mouth ?? "rest") !== "rest";
  return false;
}

type Mesh = { front: Form; back: Form | null; moved: Float32Array; uv: Float32Array; idx: Uint16Array };

function makeMesh(puppet: Puppet, layer: LayerName, cell: number): Mesh {
  const [x0, y0, x1, y1] = layerBox(puppet.character, layer);
  const small = layer.startsWith("hand") || layer.startsWith("cuff") || layer.startsWith("sleeve") || layer === "mouth" || layer === "knot";
  const nx = layer.startsWith("sleeve") ? 28 : small ? 4 : Math.max(2, Math.ceil((x1 - x0) / cell));
  const ny = layer.startsWith("sleeve") ? 6 : small ? 4 : Math.max(2, Math.ceil((y1 - y0) / cell));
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
  return { front: puppet.form(layer, rest, false), back: puppet.form(layer, rest, true), moved: new Float32Array(rest.length * 2), uv, idx };
}

// ------------------------------------------------------------------ pictures, shared by all

const images = new Map<string, HTMLImageElement>();
const loading = new Set<string>();
const waiting = new Set<() => void>();

function load(c: Character, then: () => void): () => void {
  waiting.add(then);
  for (const name of allPictures(c)) {
    const key = `${c}/${name}`;
    const url = pictureUrl(c, name);
    if (!url || loading.has(key)) continue;
    loading.add(key);
    const img = new Image();
    img.onload = () => {
      images.set(key, img);
      waiting.forEach((fn) => fn());
    };
    img.src = url;
  }
  return () => {
    waiting.delete(then);
  };
}

export type Painter = {
  kind: "webgl2" | "webgl" | "2d";
  load: (c: Character, then: () => void) => () => void;
  draw: (puppet: Puppet, t: number, out: CanvasRenderingContext2D) => void;
};

// ------------------------------------------------------------------ WebGL

const VERTEX = `
attribute vec2 pos; attribute vec2 light; attribute vec2 uv; uniform vec4 view; uniform vec2 shift; varying vec2 v; varying vec2 l;
void main() { v = uv; l = light; gl_Position = vec4((pos + shift - view.xy) * view.zw, 0.0, 1.0); }`;
// ``shadow`` above 0: only the shadow of the picture, blurred by taking it from a smaller copy.
const FRAGMENT = `
precision mediump float; varying vec2 v; varying vec2 l; uniform sampler2D pic; uniform float shadow; uniform float fade;
void main() {
  if (shadow > 0.0) {
    // The pictures are cut out close: towards their edges a shadow fades, or it would end in a line.
    vec2 e = min(v, 1.0 - v);
    gl_FragColor = vec4(0.0, 0.0, 0.0, texture2D(pic, v, 3.2).a * shadow * fade * smoothstep(0.0, 0.14, min(e.x, e.y)));
    return;
  }
  vec4 c = texture2D(pic, v, -0.6);
  gl_FragColor = vec4(min(c.rgb * l.x + c.a * l.y, vec3(c.a)), c.a) * fade;
}`;

type GL = WebGLRenderingContext | WebGL2RenderingContext;
type GLMesh = Mesh & { uvBuffer: WebGLBuffer; posBuffer: WebGLBuffer; idxBuffer: WebGLBuffer };

class GLPainter implements Painter {
  readonly kind: "webgl2" | "webgl";
  readonly load = load;
  private canvas = document.createElement("canvas");
  private gl: GL;
  private view: WebGLUniformLocation | null = null;
  private shift: WebGLUniformLocation | null = null;
  private cast: WebGLUniformLocation | null = null;
  private fade: WebGLUniformLocation | null = null;
  private meshes = new Map<string, GLMesh>();
  private textures = new Map<string, WebGLTexture>();
  private lost = false;

  constructor() {
    const how: WebGLContextAttributes = { alpha: true, premultipliedAlpha: true, antialias: true };
    // WebGL 2 for mipmaps of pictures of any size: without them fine lines shimmer.
    const gl2 = this.canvas.getContext("webgl2", how) as WebGL2RenderingContext | null;
    const gl = gl2 ?? (this.canvas.getContext("webgl", how) as WebGLRenderingContext | null);
    if (!gl) throw new Error("no WebGL");
    this.gl = gl;
    this.kind = gl2 ? "webgl2" : "webgl";
    // Sleep, a driver update or a switch of graphics cards takes the context away.
    this.canvas.addEventListener("webglcontextlost", (e) => {
      e.preventDefault();
      this.lost = true;
    });
    this.canvas.addEventListener("webglcontextrestored", () => {
      this.meshes.clear();
      this.textures.clear();
      this.setUp();
      this.lost = false;
    });
    this.setUp();
  }

  private setUp(): void {
    const gl = this.gl;
    const shader = (type: number, src: string): WebGLShader => {
      const s = gl.createShader(type)!;
      gl.shaderSource(s, src);
      gl.compileShader(s);
      return s;
    };
    const program = gl.createProgram()!;
    gl.attachShader(program, shader(gl.VERTEX_SHADER, VERTEX));
    gl.attachShader(program, shader(gl.FRAGMENT_SHADER, FRAGMENT));
    gl.bindAttribLocation(program, 0, "pos");
    gl.bindAttribLocation(program, 1, "uv");
    gl.bindAttribLocation(program, 2, "light");
    gl.linkProgram(program);
    if (!gl.getProgramParameter(program, gl.LINK_STATUS) && !gl.isContextLost()) throw new Error("the pet's shader does not work here");
    gl.useProgram(program);
    this.view = gl.getUniformLocation(program, "view");
    gl.enableVertexAttribArray(0);
    this.shift = gl.getUniformLocation(program, "shift");
    this.cast = gl.getUniformLocation(program, "shadow");
    this.fade = gl.getUniformLocation(program, "fade");
    gl.enableVertexAttribArray(1);
    gl.enableVertexAttribArray(2);
    gl.enable(gl.BLEND);
    gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
    gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, true);
  }

  private texture(key: string): WebGLTexture | null {
    const known = this.textures.get(key);
    if (known) return known;
    const img = images.get(key);
    if (!img) return null;
    const gl = this.gl;
    const tex = gl.createTexture()!;
    gl.bindTexture(gl.TEXTURE_2D, tex);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, img);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
    const mip = this.kind === "webgl2";
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, mip ? gl.LINEAR_MIPMAP_LINEAR : gl.LINEAR);
    if (mip) gl.generateMipmap(gl.TEXTURE_2D);
    this.textures.set(key, tex);
    return tex;
  }

  private mesh(puppet: Puppet, layer: LayerName): GLMesh {
    const key = `${puppet.character}/${layer}`;
    const known = this.meshes.get(key);
    if (known) return known;
    const gl = this.gl;
    const buffer = (target: number, data: Float32Array | Uint16Array): WebGLBuffer => {
      const b = gl.createBuffer()!;
      gl.bindBuffer(target, b);
      gl.bufferData(target, data as unknown as BufferSource, gl.STATIC_DRAW);
      return b;
    };
    const m = makeMesh(puppet, layer, layer === "head" ? 32 : layer === "beret" || layer === "hat" || layer === "body" ? 48 : 60);
    const made = { ...m, uvBuffer: buffer(gl.ARRAY_BUFFER, m.uv), posBuffer: gl.createBuffer()!, idxBuffer: buffer(gl.ELEMENT_ARRAY_BUFFER, m.idx) };
    this.meshes.set(key, made);
    return made;
  }

  draw(puppet: Puppet, t: number, out: CanvasRenderingContext2D): void {
    if (this.lost) return; // the last frame stays until the context is back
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
    const ratio = this.kind === "webgl2" ? 0.17 : 0; // without smaller copies a shadow would have hard edges
    for (const item of puppet.items()) {
      const { layer } = item;
      if (skipped(puppet, layer)) continue;
      const tex = this.texture(`${c}/${pictureOf(puppet, item)}`) ?? this.texture(`${c}/${layerPicture(layer)}`);
      if (!tex) continue;
      const m = this.mesh(puppet, layer);
      puppet.deform(layer, item.back ? m.back! : m.front, m.moved, t);
      gl.uniform1f(this.fade, puppet.shown(layer));
      gl.bindTexture(gl.TEXTURE_2D, tex);
      gl.bindBuffer(gl.ARRAY_BUFFER, m.posBuffer);
      gl.bufferData(gl.ARRAY_BUFFER, m.moved as unknown as BufferSource, gl.DYNAMIC_DRAW);
      gl.vertexAttribPointer(0, 2, gl.FLOAT, false, 16, 0);
      gl.vertexAttribPointer(2, 2, gl.FLOAT, false, 16, 8);
      gl.bindBuffer(gl.ARRAY_BUFFER, m.uvBuffer);
      gl.vertexAttribPointer(1, 2, gl.FLOAT, false, 0, 0);
      gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, m.idxBuffer);
      if (item.cull) {
        gl.enable(gl.CULL_FACE);
        gl.frontFace(item.back ? gl.CCW : gl.CW);
      } else gl.disable(gl.CULL_FACE);
      if (ratio && !item.back && CASTS.has(layer)) {
        // A shadow falls only on what is already there: it darkens, it never adds.
        gl.blendFuncSeparate(gl.ZERO, gl.ONE_MINUS_SRC_ALPHA, gl.ZERO, gl.ONE);
        gl.uniform2f(this.shift, layer === "head" ? 4 : 9, layer === "head" ? 30 : 15);
        gl.uniform1f(this.cast, ratio);
        gl.drawElements(gl.TRIANGLES, m.idx.length, gl.UNSIGNED_SHORT, 0);
        gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
        gl.uniform2f(this.shift, 0, 0);
        gl.uniform1f(this.cast, 0);
      }
      gl.drawElements(gl.TRIANGLES, m.idx.length, gl.UNSIGNED_SHORT, 0);
    }
    out.clearRect(0, 0, width, height);
    out.drawImage(this.canvas, 0, 0, width, height, 0, 0, width, height);
  }
}

// ------------------------------------------------------------------ plain 2D canvas

class FlatPainter implements Painter {
  readonly kind = "2d" as const;
  readonly load = load;
  private meshes = new Map<string, Mesh>();

  draw(puppet: Puppet, t: number, out: CanvasRenderingContext2D): void {
    const { width, height } = out.canvas;
    const c = puppet.character;
    const r = RIGS[c];
    const kx = width / VIEW.w;
    const ky = height / VIEW.h;
    out.setTransform(1, 0, 0, 1, 0, 0);
    out.clearRect(0, 0, width, height);
    for (const item of puppet.items()) {
      const { layer } = item;
      if (skipped(puppet, layer)) continue;
      const img = images.get(`${c}/${pictureOf(puppet, item)}`) ?? images.get(`${c}/${layerPicture(layer)}`);
      if (!img) continue;
      const key = `${c}/${layer}`;
      let m = this.meshes.get(key);
      if (!m) {
        m = makeMesh(puppet, layer, 130);
        this.meshes.set(key, m);
      }
      puppet.deform(layer, item.back ? m.back! : m.front, m.moved, t);
      const { naturalWidth: iw, naturalHeight: ih } = img;
      const alpha = puppet.shown(layer);
      for (let k = 0; k < m.idx.length; k += 3) {
        const [p, q, s] = [m.idx[k]! * 2, m.idx[k + 1]! * 2, m.idx[k + 2]! * 2];
        const X = (i: number) => (m.moved[i * 2]! * r.unit + r.x - VIEW.x) * kx;
        const Y = (i: number) => (m.moved[i * 2 + 1]! * r.unit + r.y - VIEW.y) * ky;
        const [x0, y0, x1, y1, x2, y2] = [X(p), Y(p), X(q), Y(q), X(s), Y(s)];
        if (item.cull && (x1 - x0) * (y2 - y0) - (x2 - x0) * (y1 - y0) > 0 === item.back) continue;
        const [u0, v0, u1, v1, u2, v2] = [m.uv[p]! * iw, m.uv[p + 1]! * ih, m.uv[q]! * iw, m.uv[q + 1]! * ih, m.uv[s]! * iw, m.uv[s + 1]! * ih];
        const det = (u1 - u0) * (v2 - v0) - (u2 - u0) * (v1 - v0);
        if (Math.abs(det) < 1e-6) continue;
        const a = ((x1 - x0) * (v2 - v0) - (x2 - x0) * (v1 - v0)) / det;
        const b = ((y1 - y0) * (v2 - v0) - (y2 - y0) * (v1 - v0)) / det;
        const cc = ((x2 - x0) * (u1 - u0) - (x1 - x0) * (u2 - u0)) / det;
        const d = ((y2 - y0) * (u1 - u0) - (y1 - y0) * (u2 - u0)) / det;
        // Each triangle a hair larger than it is, or the seams between them show.
        const [mx, my] = [(x0 + x1 + x2) / 3, (y0 + y1 + y2) / 3];
        const g = (x: number, y: number): [number, number] => {
          const n = Math.hypot(x - mx, y - my) || 1;
          return [x + ((x - mx) / n) * 0.8, y + ((y - my) / n) * 0.8];
        };
        out.save();
        out.globalAlpha = alpha;
        out.beginPath();
        out.moveTo(...g(x0, y0));
        out.lineTo(...g(x1, y1));
        out.lineTo(...g(x2, y2));
        out.closePath();
        out.clip();
        out.transform(a, b, cc, d, x0 - a * u0 - cc * v0, y0 - b * u0 - d * v0);
        out.drawImage(img, 0, 0);
        out.restore();
      }
    }
  }
}

let shared: Painter | undefined;

/** The page's painter. ``?paint=2d`` in the address forces the plain one (to look at it). */
export function painter(): Painter {
  if (!shared) {
    const forced = /[?&]paint=2d\b/.test(window.location.hash);
    try {
      shared = forced ? new FlatPainter() : new GLPainter();
    } catch {
      shared = new FlatPainter();
    }
  }
  return shared;
}
