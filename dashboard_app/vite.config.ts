import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'

export default defineConfig({
  plugins: [react(), tailwindcss()],
  build: {
    outDir: '../dashboard',
    emptyOutDir: true,
    assetsDir: 'assets',
    assetsInlineLimit: 0,
  },
  server: {
    proxy: {
      '/state': 'http://127.0.0.1:8765',
      '/action': 'http://127.0.0.1:8765',
      '/log': 'http://127.0.0.1:8765',
      '/article-counts': 'http://127.0.0.1:8765',
    },
  },
})
