import tailwind from "@tailwindcss/vite"
import { defineConfig } from "vite"

export default defineConfig({
  base: "./",
  define: { BUILT_AT: JSON.stringify(new Date().toISOString()) },
  plugins: [tailwind()],
  worker: { format: "es" },
  build: { target: "es2022", assetsInlineLimit: 0 },
})
