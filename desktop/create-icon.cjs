const fs = require("node:fs");
const path = require("node:path");

const pngPath = path.join(__dirname, "..", "frontend", "web", "icons", "briseis-512.png");
const outputPath = path.join(__dirname, "build", "briseis.ico");
const png = fs.readFileSync(pngPath);

if (png.toString("hex", 0, 8) !== "89504e470d0a1a0a") {
  throw new Error("Briseis icon asset is not a PNG.");
}

const width = png.readUInt32BE(16);
const height = png.readUInt32BE(20);
if (width < 256 || height < 256) {
  throw new Error(`Briseis icon must be at least 256x256; got ${width}x${height}.`);
}

const directory = Buffer.alloc(6);
directory.writeUInt16LE(0, 0);
directory.writeUInt16LE(1, 2);
directory.writeUInt16LE(1, 4);

const entry = Buffer.alloc(16);
// ICO uses zero for dimensions of 256px or larger; the embedded PNG stores the actual dimensions.
entry.writeUInt8(width >= 256 ? 0 : width, 0);
entry.writeUInt8(height >= 256 ? 0 : height, 1);
entry.writeUInt8(0, 2);
entry.writeUInt8(0, 3);
entry.writeUInt16LE(1, 4);
entry.writeUInt16LE(32, 6);
entry.writeUInt32LE(png.length, 8);
entry.writeUInt32LE(directory.length + entry.length, 12);

fs.mkdirSync(path.dirname(outputPath), { recursive: true });
fs.writeFileSync(outputPath, Buffer.concat([directory, entry, png]));
console.log(`Generated ${width}x${height} Briseis desktop icon.`);
