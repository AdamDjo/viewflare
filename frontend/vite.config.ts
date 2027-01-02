import { fileURLToPath, URL } from 'node:url'

import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// The built interface ships inside the Python package, which serves it at `/`.
export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: {
    alias: { '@': fileURLToPath(new URL('./src', import.meta.url)) },
  },
  server: {
    // Keep the browser's Host header: the API refuses changes whose Origin and Host differ.
    proxy: { '/api': { target: 'http://127.0.0.1:8000', changeOrigin: false } },
  },
  build: {
    outDir: '../backend/viewflare/web',
    emptyOutDir: true,
    // The app, and the shell of the public pages (see prerender.mjs).
    rollupOptions: { input: ['index.html', 'public.html'] },
  },
})
