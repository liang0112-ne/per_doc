import { fileURLToPath, URL } from 'node:url'

import vue from '@vitejs/plugin-vue'
import { defineConfig, loadEnv } from 'vite'

// 前端构建配置：dev 走 Vite 代理转发 /api 到后端，避免开发期跨域
export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), '')

  return {
    plugins: [vue()],
    resolve: {
      alias: {
        '@': fileURLToPath(new URL('./src', import.meta.url)),
      },
    },
    server: {
      // 显式绑定 127.0.0.1 而非默认的 localhost：
      // localhost 会解析到 IPv6 ::1，部分代理与客户端不认 IPv6 回环，
      // 导致「浏览器打不开 / 代理打不通」。与 .env.development 的约定保持一致。
      host: '127.0.0.1',
      port: Number(env.VITE_DEV_PORT || 5173),
      proxy: {
        '/api': {
          target: env.VITE_API_TARGET || 'http://127.0.0.1:8281',
          changeOrigin: true,
        },
      },
    },
    build: {
      target: 'es2022',
      outDir: 'dist',
      sourcemap: mode !== 'production',
      chunkSizeWarningLimit: 1200,
    },
  }
})
