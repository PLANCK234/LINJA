import assert from "node:assert/strict";
import { test } from "node:test";
import { qrModules, qrPath } from "../src/qr.ts";

// Read back by jsQR and zxing at every length from 1 to 213 bytes when it was written
// (2026-11-25); here only what can be checked without a reader.
test("a code has its size, its finders and its quiet zone", () => {
  for (const [length, size] of [[1, 21], [14, 21], [15, 25], [84, 37], [106, 41], [122, 45], [213, 57]] as const) {
    const rows = qrModules("x".repeat(length));
    assert.equal(rows.length, size, String(length));
    for (const [r, c] of [[0, 0], [0, size - 7], [size - 7, 0]] as const) {
      assert.deepEqual(rows[r + 3]!.slice(c, c + 7), [true, false, true, true, true, false, true]);
      assert.ok(rows[r]!.slice(c, c + 7).every(Boolean));
    }
    assert.equal(rows[size - 8]![8], true);
    assert.equal(qrPath("x".repeat(length)).size, size + 8);
  }
  assert.throws(() => qrModules("x".repeat(214)), /too long/);
});

test("the same text always gives the same code", () => {
  const row = qrModules("http://192.168.1.2:8766/p/AAAAAAAAAAAAAAAAAAAAAA").map((r) => r.map(Number).join("")).join("\n");
  assert.equal(row, qrModules("http://192.168.1.2:8766/p/AAAAAAAAAAAAAAAAAAAAAA").map((r) => r.map(Number).join("")).join("\n"));
  assert.notEqual(row, qrModules("http://192.168.1.3:8766/p/AAAAAAAAAAAAAAAAAAAAAA").map((r) => r.map(Number).join("")).join("\n"));
});
