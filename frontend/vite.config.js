import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig, loadEnv } from 'vite'

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), '')
  const target = new URL(env.API_PROXY_TARGET || 'http://127.0.0.1:8001')
  if (!['http:', 'https:'].includes(target.protocol) || !['127.0.0.1', 'localhost', '[::1]'].includes(target.hostname)
      || target.username || target.password || target.search || target.hash) {
    throw new Error('API_PROXY_TARGET must address the local FastAPI service.')
  }
  const proxy = {
    '/api': { target: target.origin },
  }
  const headers = { 'X-Frame-Options': 'DENY', 'X-Content-Type-Options': 'nosniff' }
  return {
    plugins: [react(), tailwindcss()],
    server: { host: '127.0.0.1', strictPort: true, cors: false, headers, proxy },
    preview: { host: '127.0.0.1', cors: false, headers, proxy },
  }
})
