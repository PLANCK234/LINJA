type Point = [number, number];

/** Orthographic projection keeps the original drawing aligned when the pet faces forward. */
export function projection(center: Point, yaw: number, pitch: number) {
  const [cx, cy] = center;
  const cosY = Math.cos(yaw), sinY = Math.sin(yaw);
  const cosP = Math.cos(pitch), sinP = Math.sin(pitch);
  return (x: number, y: number, depth: number): Point => {
    const dx = x - cx;
    const z = depth * cosY - dx * sinY;
    return [cx + dx * cosY + depth * sinY, cy + (y - cy) * cosP + z * sinP];
  };
}

export function ovalFalloff(x: number, y: number, cx: number, cy: number, rx: number, ry: number): number {
  const d = ((x - cx) / rx) ** 2 + ((y - cy) / ry) ** 2;
  return Math.exp(-d * 2);
}

/** Move the wrist through the cuff. The palm keeps the drawn proportions as it emerges. */
export function wristOffset(visible: number): number {
  return -13 + 28 * visible;
}
