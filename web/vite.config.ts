import { defineConfig } from "vite"
import react from "@vitejs/plugin-react"

export default defineConfig({
  plugins: [react()],
  server: { proxy: { "/api": "http://localhost:8000", "/mcp": "http://localhost:8000" } },
  build: {
    rollupOptions: {
      output: {
        manualChunks(id) {
          if (/\/node_modules\/(react|react-dom|scheduler)\//.test(id)) return "react"
          if (id.includes("/node_modules/@astryxdesign/") || id.includes("/node_modules/@stylexjs/")) return "astryx"
        },
      },
    },
  },
})
