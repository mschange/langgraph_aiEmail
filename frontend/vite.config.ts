import path from 'node:path'
import { fileURLToPath } from 'node:url'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

const root = fileURLToPath(new URL('.', import.meta.url))

function styleImport(filename: string, file: string) {
  let relative = path.relative(path.dirname(filename), path.join(root, 'src/styles', file))
  if (!relative.startsWith('.')) relative = `./${relative}`
  return relative.replace(/\\/g, '/')
}

export default defineConfig({
  plugins: [react()],
  resolve: {
    alias: {
      '@': fileURLToPath(new URL('./src', import.meta.url)),
    },
  },
  css: {
    preprocessorOptions: {
      less: {
        javascriptEnabled: true,
        additionalData: (content: string, filename: string) => {
          if (filename.replace(/\\/g, '/').includes('/styles/')) {
            return content
          }
          return `@import "${styleImport(filename, 'variables.less')}";\n@import "${styleImport(filename, 'mixins.less')}";\n${content}`
        },
      },
    },
  },
  server: {
    host: '0.0.0.0',
    port: 3000,
    strictPort: true,
    proxy: {
      '/api': {
        target: process.env.VITE_API_PROXY || 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
    },
  },
})
