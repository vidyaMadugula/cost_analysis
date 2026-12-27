import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// The browser talks to the API same-origin at /api; Vite proxies to the internal backend
// (org standard: only the UI port is published).
const backend = `http://${process.env.VITE_BACKEND_SERVICE_URL || "127.0.0.1"}:${process.env.VITE_BACKEND_SERVICE_PORT || "8000"}`;
export default defineConfig({
  plugins: [react()],
  server: { host: "0.0.0.0", port: 5020, proxy: { "/api": { target: backend, changeOrigin: false } } },
  preview: { host: "0.0.0.0", port: 5020, proxy: { "/api": { target: backend, changeOrigin: false } } },
  build: { sourcemap: false, chunkSizeWarningLimit: 1200 },
});
