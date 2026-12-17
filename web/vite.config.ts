import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// In normal mode the app calls /api and Vite passes it to the backend on 8000.
// With VITE_MOCK=1 nothing leaves the browser.
export default defineConfig({
  plugins: [react()],
  build: { target: 'es2022' },
  server: {
    port: 5173,
    proxy: { '/api': { target: 'http://localhost:8000', changeOrigin: true } },
  },
})
