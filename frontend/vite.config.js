import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// In development, /api/control and /api/data are proxied to the local services (same paths as nginx).
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      "/api/control": { target: "http://localhost:8116", rewrite: (p) => p.replace(/^\/api\/control/, "") },
      "/api/data": { target: "http://localhost:8117", rewrite: (p) => p.replace(/^\/api\/data/, "") },
    },
  },
  build: { outDir: "dist" },
});
