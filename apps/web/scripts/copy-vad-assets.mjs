// Copies the voice-activity-detection model + WebAssembly runtime into public/vad so they are
// served from OUR origin (no third-party CDN: privacy, offline use, CSP-friendly).
import { cpSync, existsSync, mkdirSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const out = join(root, "public", "vad");
mkdirSync(out, { recursive: true });
const vad = join(root, "node_modules", "@ricky0123", "vad-web", "dist");
const ort = join(root, "node_modules", "onnxruntime-web", "dist");
const files = [
  [vad, "silero_vad_v5.onnx"], [vad, "vad.worklet.bundle.min.js"],
  [ort, "ort-wasm-simd-threaded.wasm"], [ort, "ort-wasm-simd-threaded.mjs"],
];
for (const [dir, name] of files) {
  if (!existsSync(join(dir, name))) {
    console.warn(`[vad] missing ${name}; voice input will be unavailable`);
    continue;
  }
  cpSync(join(dir, name), join(out, name));
}
console.log(`[vad] assets copied to ${out}`);
