import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// `npm run dev` proxies /api to a running `linja serve` (default port 8765).
export default defineConfig({
  plugins: [react()],
  server: { proxy: { "/api": "http://127.0.0.1:8765" } },
  // The desktop shell runs in the system's own web view (DESIGN §6 跨系统): WebView2, WKWebView of
  // macOS 12 and later, WebKitGTK 2.40 and later.
  build: { outDir: "dist", emptyOutDir: true, target: ["es2021", "safari15", "chrome100"] },
});
