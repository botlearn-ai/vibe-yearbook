// Decode a .zst file from stdin. Node 22.15+ stops after the first frame and accepts a truncated
// one without an error, so walk the frame and block headers first (RFC 8878, section 3.1).
"use strict";
const fs = require("fs");
const zlib = require("zlib");
const { pipeline } = require("stream/promises");

if (!zlib.createZstdDecompress) process.exit(9);

async function main() {
  const size = fs.fstatSync(0).size;
  const buffer = Buffer.alloc(4);
  const read = (at, n) => {
    if (fs.readSync(0, buffer, 0, n, at) < n) throw new Error("truncated");
    return buffer.readUIntLE(0, n);
  };
  for (let at = 0; at < size;) {
    const start = at;
    const magic = read(at, 4);
    if (magic >>> 4 === 0x184d2a5) { // Skippable frame.
      at += 8 + read(at + 4, 4);
      continue;
    }
    if (magic !== 0xfd2fb528) throw new Error("not zstd");
    const flags = read(at + 4, 1);
    const single = (flags >> 5) & 1;
    at += 6 - single + [0, 1, 2, 4][flags & 3] + [single, 2, 4, 8][flags >> 6];
    for (let last = 0; !last;) {
      const block = read(at, 3);
      last = block & 1;
      at += 3 + (((block >> 1) & 3) === 1 ? 1 : block >> 3);
    }
    at += 4 * ((flags >> 2) & 1);
    if (at > size) throw new Error("truncated");
    await pipeline(fs.createReadStream("", { fd: 0, autoClose: false, start, end: at - 1 }),
      zlib.createZstdDecompress(), process.stdout, { end: false });
  }
}

main().catch(() => process.exit(8));
