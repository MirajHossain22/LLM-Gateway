import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'
import { fileURLToPath, URL } from 'node:url'

export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: { alias: { '@': fileURLToPath(new URL('./src', import.meta.url)) } },
  build: { outDir: '../app/static', emptyOutDir: true },
  server: {
    port: 5173,
    proxy: Object.fromEntries(['/admin', '/v1', '/health', '/ready', '/metrics', '/docs', '/openapi.json']
      .map(path => [path, 'http://127.0.0.1:8000'])),
  },
})
