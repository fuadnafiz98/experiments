import { resolve } from "node:path"
import tailwindcss from "@tailwindcss/vite"
import react from "@vitejs/plugin-react"
import { defineConfig } from "vite"

const api = process.env.BRAIN_API_URL ?? "http://localhost:8000"

export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: {
    alias: {
      "@": resolve(import.meta.dirname, "./src"),
    },
  },
  server: {
    port: 5173,
    proxy: {
      "/api": { target: api, changeOrigin: true },
      // Development-only backends for stress-testing the UI (see the README).
      "/__worst/api": { target: process.env.BRAIN_WORST_API_URL ?? "http://localhost:8001", changeOrigin: true, rewrite: (p) => p.replace(/^\/__worst/, "") },
      "/__empty/api": { target: process.env.BRAIN_EMPTY_API_URL ?? "http://localhost:8002", changeOrigin: true, rewrite: (p) => p.replace(/^\/__empty/, "") },
    },
  },
})
