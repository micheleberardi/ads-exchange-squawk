import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// AviationWeather.gov sends no CORS headers, so the browser reaches it through a same-origin
// path. In production, map /wx/* to https://aviationweather.gov/* on the host (see README).
const proxy = {
  '/wx': {
    target: 'https://aviationweather.gov',
    changeOrigin: true,
    rewrite: (p: string) => p.replace(/^\/wx/, ''),
    headers: { 'User-Agent': 'TowerTalk educational simulator' },
  },
}

export default defineConfig({
  plugins: [react()],
  server: { port: 5183, strictPort: true, proxy },
  preview: { port: 5184, strictPort: true, proxy },
  build: { chunkSizeWarningLimit: 900 },
})
