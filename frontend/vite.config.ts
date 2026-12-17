// ============================================================================
// Vite 构建与开发服务器配置
// ============================================================================

import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// defineConfig 本身不做任何事，它的价值是让传入的对象获得完整类型提示，
// 写错字段名（比如把 server.proxy 拼成 server.proxies）时 TS 会直接报错。
export default defineConfig({
  // react 插件负责两件事：把 JSX 编译成 JS，以及给 React 组件接上
  // Fast Refresh（改代码后只热更新受影响的组件，保留组件内部状态）。
  plugins: [react()],

  server: {
    // 固定 3000 端口。不写的话 Vite 默认用 5173，
    // 而且端口被占用时会自动往后找一个（5174、5175…），
    // 那样每次启动地址都可能不一样，书签和文档里的链接就全失效了。
    // 注意：Vite 默认只监听 localhost；要在容器里或从别的机器访问，
    // 需要额外加 host: '0.0.0.0'（frontend/Dockerfile 的启动命令里就是这么传的）。
    port: 3000,

    // -----------------------------------------------------------------------
    // 开发环境反向代理
    //
    // 前端跑在 3000，后端跑在 8000，浏览器直接跨端口请求会被同源策略拦下。
    // 这里让 Vite 的开发服务器代劳：浏览器请求 /api/xxx（同源，不触发 CORS），
    // Vite 在服务端把它转发到 http://localhost:8000/api/xxx。
    //
    // 好处是前端代码里可以只写相对路径 '/api/v1'，
    // 开发环境和生产环境（由 nginx 做同样的转发）用的是同一份代码，
    // 不需要按环境注入 API 地址。
    //
    // changeOrigin: true 会把转发请求的 Host 头改成目标地址（localhost:8000）。
    // 后端如果做了 Host 校验或者要生成绝对 URL，这个头不对就会出问题。
    // -----------------------------------------------------------------------
    proxy: {
      '/api': {
        // 本机开发走 localhost:8000。docker compose 里前端容器访问不到自己的 localhost，
        // 用 VITE_API_PROXY=http://backend:8000 指到后端服务。
        target: process.env.VITE_API_PROXY || 'http://localhost:8000',
        changeOrigin: true,
      },
    },
  },

  // 关于 Less：不需要在这里配任何插件。
  // Vite 内置了对 .less / .sass / .stylus 的支持，只要把对应的预处理器
  // 装成 devDependency（本项目是 less@^4.2.0，4.x 没有 4.9）就能直接 import。
  //
  // 本项目选择显式 @import (reference)：每个 .less 文件在头部声明依赖，
  // 「这个文件用了哪些变量」一眼可见，排查时不用去猜构建配置注入过什么。
  // 如果偏好隐式注入（每个文件自动拿到变量和混入、不必逐个 @import），
  // 可以改用 css.preprocessorOptions.less.additionalData。
})
