import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// In development the page runs on :5173 and the Python server on :8000, so we forward the API calls.
const api = 'http://localhost:8000'
export default defineConfig({
  plugins: [react()],
  server: { proxy: { '/api': api, '/health': api } },
  build: { outDir: 'dist', sourcemap: false },
})
