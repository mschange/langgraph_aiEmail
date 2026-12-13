import { AuditOutlined, MailOutlined, SettingOutlined } from '@ant-design/icons'
import { App as AntdApp, Layout, Menu } from 'antd'
import { Navigate, Route, Routes, useLocation, useNavigate } from 'react-router-dom'
import { bindMessage } from './api'
import EmailDetail from './pages/EmailDetail'
import EmailList from './pages/EmailList'
import ReviewPanel from './pages/ReviewPanel'
import Settings from './pages/Settings'
import './App.less'

const { Header, Sider, Content } = Layout

export default function App() {
  const { message } = AntdApp.useApp()
  const location = useLocation()
  const navigate = useNavigate()
  bindMessage(message)

  const selected = location.pathname.startsWith('/review')
    ? '/review'
    : location.pathname.startsWith('/settings')
      ? '/settings'
      : '/emails'

  return (
    <Layout className="app-shell">
      <Sider width={216} className="app-sider" theme="dark">
        <div className="brand">邮件智能回复</div>
        <Menu
          theme="dark"
          mode="inline"
          selectedKeys={[selected]}
          items={[
            { key: '/emails', icon: <MailOutlined />, label: '邮件列表' },
            { key: '/review', icon: <AuditOutlined />, label: '审核工作台' },
            { key: '/settings', icon: <SettingOutlined />, label: '系统配置' },
          ]}
          onClick={({ key }) => navigate(key)}
        />
      </Sider>
      <Layout className="app-main">
        <Header className="app-header">没有审核通过的草稿不会发送</Header>
        <Content className="app-content">
          <Routes>
            <Route path="/" element={<Navigate to="/emails" replace />} />
            <Route path="/emails" element={<EmailList />} />
            <Route path="/emails/:id" element={<EmailDetail />} />
            <Route path="/review" element={<ReviewPanel />} />
            <Route path="/settings" element={<Settings />} />
          </Routes>
        </Content>
      </Layout>
    </Layout>
  )
}
