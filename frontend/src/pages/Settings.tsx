import { useEffect, useState } from 'react'
import { App, Card, Descriptions, Spin, Tag } from 'antd'
import { fetchAIConfig, fetchEmailConfig } from '../api'
import { errorText, type AIConfig, type EmailConfig } from '../api/types'
import './Settings.less'

export default function Settings() {
  const { message } = App.useApp()
  const [email, setEmail] = useState<EmailConfig>()
  const [ai, setAI] = useState<AIConfig>()
  const [loading, setLoading] = useState(false)

  useEffect(() => {
    let alive = true
    setLoading(true)
    Promise.all([fetchEmailConfig(), fetchAIConfig()])
      .then(([emailConfig, aiConfig]) => {
        if (!alive) return
        setEmail(emailConfig.data as EmailConfig)
        setAI(aiConfig.data as AIConfig)
      })
      .catch((error: unknown) => {
        if (!alive) return
        message.error(errorText(error, '加载配置失败'))
        setEmail(undefined)
        setAI(undefined)
      })
      .finally(() => {
        if (alive) setLoading(false)
      })
    return () => {
      alive = false
    }
  }, [])

  return (
    <div className="settings-page">
      <div className="page-header">
        <div>
          <div className="page-title">系统配置</div>
          <div className="page-desc">只读。用来确认启动时读到的环境变量。授权码和 API Key 不会出现在这里。</div>
        </div>
      </div>
      <Spin spinning={loading}>
        <div className="settings-scroll">
          <Card title="邮箱" className="settings-card">
            <Descriptions column={2} bordered size="small">
              <Descriptions.Item label="IMAP 主机">{email?.imap_host || '—'}</Descriptions.Item>
              <Descriptions.Item label="IMAP 端口">{email?.imap_port ?? '—'}</Descriptions.Item>
              <Descriptions.Item label="IMAP 账号">{email?.imap_user || '未填写'}</Descriptions.Item>
              <Descriptions.Item label="SMTP 主机">{email?.smtp_host || '—'}</Descriptions.Item>
              <Descriptions.Item label="SMTP 端口">{email?.smtp_port ?? '—'}</Descriptions.Item>
              <Descriptions.Item label="SMTP 账号">{email?.smtp_user || '未填写'}</Descriptions.Item>
            </Descriptions>
          </Card>
          <Card title="模型" className="settings-card">
            <Descriptions column={2} bordered size="small">
              <Descriptions.Item label="模型">{ai?.deepseek_model || '—'}</Descriptions.Item>
              <Descriptions.Item label="temperature">{ai?.deepseek_temperature ?? '—'}</Descriptions.Item>
              <Descriptions.Item label="接口地址">{ai?.deepseek_api_base || '—'}</Descriptions.Item>
              <Descriptions.Item label="API Key">{configured(ai?.api_key_set)}</Descriptions.Item>
            </Descriptions>
          </Card>
        </div>
      </Spin>
    </div>
  )
}

function configured(value?: boolean) {
  if (value) return <Tag color="success">已配置</Tag>
  return <Tag color="error">未配置</Tag>
}
