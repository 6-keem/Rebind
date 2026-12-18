import { resolve } from "node:path"
import tailwindcss from "@tailwindcss/vite"
import react from "@vitejs/plugin-react"
import { defineConfig } from "vite"

const backend = process.env.REBIND_URL ?? "http://127.0.0.1:8765"

export default defineConfig({
  plugins: [react(), tailwindcss()],
  base: "/",
  build: {
    outDir: resolve(import.meta.dirname, "../web/app"),
    emptyOutDir: true,
  },
  server: {
    proxy: {
      "/api": backend,
      "/books": backend,
      "/static": backend,
    },
  },
  resolve: {
    alias: {
      "@": resolve(import.meta.dirname, "./src"),
    },
  },
})
