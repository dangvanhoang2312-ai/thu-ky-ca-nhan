import { cpSync, existsSync, mkdirSync, rmSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const rootDir = join(dirname(fileURLToPath(import.meta.url)), "..");
const outDir = join(rootDir, "www");

if (existsSync(outDir)) {
  rmSync(outDir, { recursive: true, force: true });
}
mkdirSync(outDir, { recursive: true });

const items = [
  "index.html",
  "styles.css",
  "db.js",
  "app.js",
  "manifest.json",
  "service-worker.js",
  "icons"
];

for (const item of items) {
  const src = join(rootDir, item);
  if (existsSync(src)) {
    cpSync(src, join(outDir, item), { recursive: true });
  }
}

console.log("[Thư ký Mobile] Đã đóng gói thư mục www/ cho Capacitor.");
