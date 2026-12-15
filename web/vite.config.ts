import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Dev: `npm run dev` on :5173 forwards /api to the local FastAPI server on :8765.
// Build: `npm run build` writes dist/, which FastAPI serves at / (see backend/app/main.py).
export default defineConfig({
  plugins: [react()],
  server: { port: 5173, proxy: { "/api": "http://127.0.0.1:8765" } },
  build: { outDir: "dist", chunkSizeWarningLimit: 4000 },
});
