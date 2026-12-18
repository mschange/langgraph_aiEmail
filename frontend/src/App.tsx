// ============================================================================
// 应用外壳：左侧导航 + 右侧内容区
//
// 职责边界：
//   - 只负责「框架」——Sider 菜单、Header 标题、Content 容器、路由表
//   - 不负责任何业务：数据请求、状态管理都在各页面组件里
//
// 布局要点（详细推导见 App.less 和 styles/global.less 的注释）：
//   整页不产生滚动条，滚动只发生在 Content 里面各页面自己的容器里。
//   要实现这一点，从 100vh 到最内层滚动容器之间的每一层都必须
//   要么有确定高度，要么显式写 min-height: 0，缺一个环节整条链就断。
// ============================================================================

import { Routes, Route, Navigate } from 'react-router-dom'
import { App as AntdApp, Layout, Menu } from 'antd'
import { MailOutlined, AuditOutlined, SettingOutlined } from '@ant-design/icons'
import { useNavigate, useLocation } from 'react-router-dom'
import EmailList from './pages/EmailList'
import EmailDetail from './pages/EmailDetail'
import ReviewPanel from './pages/ReviewPanel'
import Settings from './pages/Settings'
import './App.less'

// antd 的 Layout 是复合组件，把三个子部件解构出来写起来更短。
// Sider / Header / Content 本质都是带了预设样式的 div，
// 都接受 className，所以样式全部下沉到 App.less。
const { Header, Sider, Content } = Layout

// ---------------------------------------------------------------------------
// 菜单项配置。
//
// key 直接写成路由路径，这样 onClick 里可以拿到 key 直接 navigate，
// 不需要再维护一份「菜单项 → 路径」的映射表。
// 同时 selectedKeys 也靠路径反推（见下面的 split 逻辑），
// 三处共用同一个字符串，不会出现「点了菜单但高亮跑偏」的不一致。
//
// 放在组件外面定义：icon 是 JSX 元素，每次渲染都重新创建的话，
// Menu 会认为 items 引用变了而做无谓的重渲染。
// ---------------------------------------------------------------------------
const menuItems = [
  { key: '/emails', icon: <MailOutlined />, label: '邮件列表' },
  { key: '/reviews', icon: <AuditOutlined />, label: '审核工作台' },
  { key: '/settings', icon: <SettingOutlined />, label: '系统配置' },
]

export default function App() {
  // navigate 用来响应菜单点击；location 用来反推当前该高亮哪个菜单项
  const navigate = useNavigate()
  const location = useLocation()

  // -------------------------------------------------------------------------
  // 从当前 URL 算出应该高亮的菜单 key。
  //
  // 为什么要 split 而不是直接用 location.pathname：
  //   详情页的路径是 /emails/abc-123，它不在 menuItems 里，
  //   直接拿去匹配的话菜单会一个都不高亮，用户看不出自己在哪个板块。
  //   取第一段得到 /emails，详情页就仍然高亮「邮件列表」，符合直觉。
  //
  // 根路径 / 的 split 结果是 ['', '']，第二段是空串（falsy），
  // 这时兜底到 '/emails'。实际上根路径会被下面的通配路由重定向走，
  // 这个兜底只是防止渲染过程中出现「菜单全灰」的一帧。
  // -------------------------------------------------------------------------
  const firstSegment = location.pathname.split('/')[1]
  const selectedKey = firstSegment ? `/${firstSegment}` : '/emails'

  return (
    // 页面用 App.useApp() 取 message，必须有这层，否则提示出不来。
    <AntdApp>
    {/* 最外层横向 flex 容器，高度锁死一屏 */}
    <Layout className="app-shell">
      <Sider theme="dark" className="app-sider">
        <div className="app-logo">邮件智能回复</div>
        <Menu
          theme="dark"
          mode="inline"
          selectedKeys={[selectedKey]}
          items={menuItems}
          onClick={({ key }) => navigate(key)}
        />
      </Sider>

      {/* 内层纵向 Layout：上 Header 下 Content。
          app-main 的唯一职责是 min-height: 0，理由见 App.less 的注释。 */}
      <Layout className="app-main">
        <Header className="app-header">邮件智能回复系统</Header>

        {/* Content 是所有路由页面的父容器。
            app-content 把高度收口成「确定值 + overflow:hidden + 列 flex」，
            页面根节点再用 .page-root() 接过去继续往下分配。 */}
        <Content className="app-content">
          <Routes>
            <Route path="/emails" element={<EmailList />} />
            {/* :id 是动态段，详情页用 useParams() 取。
                注意它必须写在 /emails 之后没关系——react-router v6 会按
                「匹配精确度」而不是「声明顺序」排序，静态段优先于动态段。 */}
            <Route path="/emails/:id" element={<EmailDetail />} />
            <Route path="/reviews" element={<ReviewPanel />} />
            <Route path="/settings" element={<Settings />} />
            {/* 兜底：任何未匹配的路径都重定向到邮件列表。
                replace 是为了不往浏览器历史里塞一条无效记录，
                否则用户按返回键会退回到那个 404 路径、再被重定向一次，形成死循环。 */}
            <Route path="*" element={<Navigate to="/emails" replace />} />
          </Routes>
        </Content>
      </Layout>
    </Layout>
    </AntdApp>
  )
}
