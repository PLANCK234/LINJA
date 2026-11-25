/* A QR code as a grid of modules (ISO/IEC 18004): byte mode, error correction M, versions
 * 1 to 10 (213 bytes), which is all the phone link needs. Written here because it is the only
 * use of one in LINJA (REQUIREMENTS §4.14). */

/** Per version: error correction codewords per block, then [blocks, data codewords] groups. */
const BLOCKS: [number, [number, number][]][] = [
  [10, [[1, 16]]],
  [16, [[1, 28]]],
  [26, [[1, 44]]],
  [18, [[2, 32]]],
  [24, [[2, 43]]],
  [16, [[4, 27]]],
  [18, [[4, 31]]],
  [22, [[2, 38], [2, 39]]],
  [22, [[3, 36], [2, 37]]],
  [26, [[4, 43], [1, 44]]],
]; // prettier-ignore
const ALIGN = [[], [6, 18], [6, 22], [6, 26], [6, 30], [6, 34], [6, 22, 38], [6, 24, 42], [6, 26, 46], [6, 28, 50]];

// GF(256) with the polynomial 0x11d.
const EXP = new Uint8Array(512);
const LOG = new Uint8Array(256);
for (let i = 0, x = 1; i < 255; i++) {
  EXP[i] = x;
  LOG[x] = i;
  x = x & 0x80 ? (x << 1) ^ 0x11d : x << 1;
}
for (let i = 255; i < 512; i++) EXP[i] = EXP[i - 255]!;
const mul = (a: number, b: number) => (a && b ? EXP[LOG[a]! + LOG[b]!]! : 0);

/** The remainder of data·x^n divided by the Reed-Solomon generator of degree n. */
function correction(data: Uint8Array, n: number): Uint8Array {
  let gen = [1];
  for (let i = 0; i < n; i++) {
    const next = new Array<number>(gen.length + 1).fill(0);
    gen.forEach((c, j) => {
      next[j]! ^= c;
      next[j + 1]! ^= mul(c, EXP[i]!);
    });
    gen = next;
  }
  const rest = new Uint8Array(data.length + n);
  rest.set(data);
  for (let i = 0; i < data.length; i++) {
    const lead = rest[i]!;
    if (lead) for (let j = 0; j < gen.length; j++) rest[i + j]! ^= mul(gen[j]!, lead);
  }
  return rest.slice(data.length);
}

function codewords(bytes: Uint8Array, version: number): Uint8Array {
  const [ecc, groups] = BLOCKS[version - 1]!;
  const capacity = groups.reduce((n, [count, size]) => n + count * size, 0);
  const bits: number[] = [];
  const put = (value: number, width: number) => {
    for (let i = width - 1; i >= 0; i--) bits.push((value >> i) & 1);
  };
  put(0b0100, 4); // byte mode
  put(bytes.length, version < 10 ? 8 : 16);
  bytes.forEach((b) => put(b, 8));
  put(0, Math.min(4, capacity * 8 - bits.length));
  while (bits.length % 8) bits.push(0);
  const data = new Uint8Array(capacity);
  for (let i = 0; i < bits.length; i++) data[i >> 3]! |= bits[i]! << (7 - (i % 8));
  for (let i = bits.length >> 3, pad = 0xec; i < capacity; i++, pad ^= 0xec ^ 0x11) data[i] = pad;

  const blocks: Uint8Array[] = [];
  let at = 0;
  for (const [count, size] of groups)
    for (let i = 0; i < count; i++) {
      blocks.push(data.slice(at, at + size));
      at += size;
    }
  const ends = blocks.map((b) => correction(b, ecc));
  const out: number[] = [];
  const longest = Math.max(...blocks.map((b) => b.length));
  for (let i = 0; i < longest; i++) for (const b of blocks) if (i < b.length) out.push(b[i]!);
  for (let i = 0; i < ecc; i++) for (const e of ends) out.push(e[i]!);
  return Uint8Array.from(out);
}

const MASKS: ((r: number, c: number) => boolean)[] = [
  (r, c) => (r + c) % 2 === 0,
  (r) => r % 2 === 0,
  (_, c) => c % 3 === 0,
  (r, c) => (r + c) % 3 === 0,
  (r, c) => (Math.floor(r / 2) + Math.floor(c / 3)) % 2 === 0,
  (r, c) => ((r * c) % 2) + ((r * c) % 3) === 0,
  (r, c) => (((r * c) % 2) + ((r * c) % 3)) % 2 === 0,
  (r, c) => (((r + c) % 2) + ((r * c) % 3)) % 2 === 0,
];

/** `value` followed by its BCH remainder. */
function bch(value: number, generator: number, extra: number): number {
  let rest = value << extra;
  const top = 31 - Math.clz32(generator);
  for (let i = 31 - Math.clz32(rest || 1); i >= top && rest; i = 31 - Math.clz32(rest)) rest ^= generator << (i - top);
  return (value << extra) | rest;
}

type Grid = { size: number; dark: Uint8Array; fixed: Uint8Array };

function frame(version: number): Grid {
  const size = 17 + 4 * version;
  const g: Grid = { size, dark: new Uint8Array(size * size), fixed: new Uint8Array(size * size) };
  const set = (r: number, c: number, on: boolean) => {
    if (r < 0 || c < 0 || r >= size || c >= size) return;
    g.dark[r * size + c] = on ? 1 : 0;
    g.fixed[r * size + c] = 1;
  };
  const finder = (r0: number, c0: number) => {
    for (let r = -1; r <= 7; r++)
      for (let c = -1; c <= 7; c++) {
        const ring = Math.max(Math.abs(r - 3), Math.abs(c - 3));
        set(r0 + r, c0 + c, ring !== 2 && ring <= 3);
      }
  };
  for (let i = 8; i < size - 8; i++) {
    set(6, i, i % 2 === 0);
    set(i, 6, i % 2 === 0);
  }
  finder(0, 0);
  finder(0, size - 7);
  finder(size - 7, 0);
  const marks = ALIGN[version - 1]!;
  const last = marks[marks.length - 1];
  for (const r of marks)
    for (const c of marks) {
      if ((r === 6 && c === 6) || (r === 6 && c === last) || (r === last && c === 6)) continue;
      for (let y = -2; y <= 2; y++) for (let x = -2; x <= 2; x++) set(r + y, c + x, Math.max(Math.abs(y), Math.abs(x)) !== 1);
    }
  if (version >= 7) {
    const info = bch(version, 0x1f25, 12);
    for (let i = 0; i < 18; i++) {
      const on = ((info >> i) & 1) === 1;
      set(Math.floor(i / 3), size - 11 + (i % 3), on);
      set(size - 11 + (i % 3), Math.floor(i / 3), on);
    }
  }
  return g;
}

/** Error correction level and mask, twice, around the finders. */
function format(g: Grid, mask: number): void {
  const bits = bch(mask, 0x537, 10) ^ 0x5412; // level M is 00
  const { size } = g;
  const set = (r: number, c: number, i: number) => {
    g.dark[r * size + c] = (bits >> i) & 1;
    g.fixed[r * size + c] = 1;
  };
  for (let i = 0; i < 15; i++) {
    // Beside the top left finder, skipping the timing pattern.
    if (i < 6) set(i, 8, i);
    else if (i < 8) set(i + 1, 8, i);
    else if (i === 8) set(8, 7, i);
    else set(8, 14 - i, i);
    // Beside the other two.
    if (i < 8) set(8, size - 1 - i, i);
    else set(size - 15 + i, 8, i);
  }
  g.dark[(size - 8) * size + 8] = 1; // always dark
  g.fixed[(size - 8) * size + 8] = 1;
}

function fill(g: Grid, words: Uint8Array, mask: number): void {
  const { size } = g;
  let bit = 0;
  let up = true;
  for (let right = size - 1; right > 0; right -= 2, up = !up) {
    if (right === 6) right = 5; // the timing column
    for (let k = 0; k < size; k++) {
      const r = up ? size - 1 - k : k;
      for (const c of [right, right - 1]) {
        const i = r * size + c;
        if (g.fixed[i]) continue;
        const value = bit < words.length * 8 ? (words[bit >> 3]! >> (7 - (bit % 8))) & 1 : 0;
        bit++;
        g.dark[i] = value ^ (MASKS[mask]!(r, c) ? 1 : 0);
      }
    }
  }
}

/** How hard a pattern is to read; the mask with the lowest is used. */
function penalty({ size, dark }: Grid): number {
  let score = 0;
  const line = (at: (i: number) => number) => {
    let run = 1;
    for (let i = 1; i <= size; i++) {
      if (i < size && at(i) === at(i - 1)) run++;
      else {
        if (run >= 5) score += run - 2;
        run = 1;
      }
    }
    // Looks like a finder: dark 1 1 3 1 1 with four light modules on one side.
    for (let i = 0; i + 11 <= size; i++) {
      let word = 0;
      for (let k = 0; k < 11; k++) word = (word << 1) | at(i + k);
      if (word === 0b10111010000 || word === 0b00001011101) score += 40;
    }
  };
  for (let n = 0; n < size; n++) {
    line((i) => dark[n * size + i]!);
    line((i) => dark[i * size + n]!);
  }
  for (let r = 0; r + 1 < size; r++)
    for (let c = 0; c + 1 < size; c++) {
      const i = r * size + c;
      if (dark[i] === dark[i + 1] && dark[i] === dark[i + size] && dark[i] === dark[i + size + 1]) score += 3;
    }
  const share = dark.reduce((n, d) => n + d, 0) / (size * size);
  return score + Math.floor(Math.abs(share * 100 - 50) / 5) * 10;
}

/** Rows of modules, true for dark. Throws when the text is too long. */
export function qrModules(text: string): boolean[][] {
  const bytes = new TextEncoder().encode(text);
  let version = 0;
  for (let v = 1; v <= BLOCKS.length && !version; v++) {
    const room = BLOCKS[v - 1]![1].reduce((n, [count, size]) => n + count * size, 0) * 8;
    if (4 + (v < 10 ? 8 : 16) + bytes.length * 8 <= room) version = v;
  }
  if (!version) throw new Error("too long for a QR code");
  const words = codewords(bytes, version);
  let best: Grid | null = null;
  let least = Infinity;
  for (let mask = 0; mask < MASKS.length; mask++) {
    const g = frame(version);
    format(g, mask);
    fill(g, words, mask);
    const score = penalty(g);
    if (score < least) {
      least = score;
      best = g;
    }
  }
  const { size, dark } = best!;
  return Array.from({ length: size }, (_, r) => Array.from({ length: size }, (_, c) => dark[r * size + c] === 1));
}

/** One SVG path for all dark modules, in module units with a four-module quiet zone. */
export function qrPath(text: string): { path: string; size: number } {
  const rows = qrModules(text);
  let path = "";
  rows.forEach((row, r) => {
    for (let c = 0; c < row.length; c++) {
      if (!row[c]) continue;
      let end = c;
      while (end + 1 < row.length && row[end + 1]) end++;
      path += `M${c + 4} ${r + 4}h${end - c + 1}v1h-${end - c + 1}z`;
      c = end;
    }
  });
  return { path, size: rows.length + 8 };
}
