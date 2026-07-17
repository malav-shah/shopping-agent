import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react()],
  server: {
    // Listen on the LAN so the app can be opened from a phone via
    // http://<machine-ip>:5173.
    host: true,
    // Proxy the backend through the dev server: the browser only ever talks
    // to :5173 (same-origin, no CORS, and no firewall rule needed for python).
    proxy: {
      '/api': {
        target: 'http://localhost:8000',
        changeOrigin: true,
        rewrite: (p) => p.replace(/^\/api/, ''),
      },
    },
  },
})
