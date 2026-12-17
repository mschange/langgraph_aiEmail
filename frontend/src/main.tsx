// ============================================================================
// 应用入口
//
// 这里只做三件事：挂载 React、套上全局 Provider、引入全局样式。
// 任何业务逻辑都不应该出现在这个文件里。
// ============================================================================

import React from 'react'
import ReactDOM from 'react-dom/client'
import { BrowserRouter } from 'react-router-dom'
import { ConfigProvider } from 'antd'
import zhCN from 'antd/locale/zh_CN'

// 全局样式必须在 App 之前引入。
//
// ES module 的 import 会按源码顺序执行，打包器也是按这个顺序把各文件的 CSS
// 拼进同一个产物里的。先引 global.less，基础重置和 .fill-tabs 这类通用覆盖
// 就排在前面；随后 App.less 和各页面 .less 才加载，同权重时后者胜出，
// 页面可以正常覆盖全局规则。反过来写的话，全局样式会盖掉页面样式，
// 而且这种 bug 只在权重刚好相等时才出现，很难定位。
import './styles/global.less'

import App from './App'

// document.getElementById('root')! 的非空断言：
// index.html 里一定有 <div id="root">，缺了它整个应用都渲染不出来，
// 这属于「不可能发生」的情况，用 ! 断言比加一段运行时判空更合适。
ReactDOM.createRoot(document.getElementById('root')!).render(
  // StrictMode 会在开发环境故意把每个组件的渲染和 effect 各跑两遍，
  // 用来暴露「没做清理」和「依赖不纯」的副作用。
  // 生产构建不受影响，只保留一次渲染。
  <React.StrictMode>
    {/* ConfigProvider 是 antd 的全局配置入口。
        传 zhCN 是为了让 antd 内置组件的文案变成中文——
        比如 Table 分页器的「共 X 条」、DatePicker 的月份名、
        Modal 默认的「确定/取消」按钮。不传的话这些位置会显示英文。 */}
    <ConfigProvider locale={zhCN}>
      {/* BrowserRouter 用 History API 管理路由，URL 里没有 # 号。
          代价是刷新非根路径时服务端必须把请求兜回 index.html，
          这个 rewrite 由 vite.config.ts 的 dev server 和生产部署的 nginx 各自负责。 */}
      <BrowserRouter>
        <App />
      </BrowserRouter>
    </ConfigProvider>
  </React.StrictMode>,
)
