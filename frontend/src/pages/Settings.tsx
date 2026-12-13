import { useEffect, useState } from 'react'
import { Card, Descriptions, Spin, Tag } from 'antd'
import { getAIConfig, getEmailConfig, type AIConfig, type EmailConfig } from '@/api'
import './Settings.less'

export default function Settings() {
  const [email, setEmail] = useState<EmailConfig>()
  const [ai, setAI] = useState<AIConfig>()
  const [loading, setLoading] = useState(false)

  useEffect(() => {
    let alive = true
    setLoading(true)
    Promise.all([getEmailConfig(), getAIConfig()])
      .then(([emailConfig, aiConfig]) => {
        if (!alive) return
        setEmail(emailConfig)
        setAI(aiConfig)
      })
      .catch(() => {
        if (!alive) return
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
          <div className="page-desc">只读展示。授权码和 API Key 只告诉你有没有配，不明文返回。</div>
        </div>
      </div>
      <Spin spinning={loading}>
        <div className="settings-scroll">
          <Card title="邮箱" className="settings-card">
            <Descriptions column={2} bordered size="small">
              <Descriptions.Item label="IMAP 主机">{email?.imap_host || '—'}</Descriptions.Item>
              <Descriptions.Item label="IMAP 端口">{email?.imap_port ?? '—'}</Descriptions.Item>
              <Descriptions.Item label="IMAP 账号">{email?.imap_user || '未填写'}</Descriptions.Item>
              <Descriptions.Item label="IMAP 文件夹">{email?.imap_folder || '—'}</Descriptions.Item>
              <Descriptions.Item label="IMAP 授权码">{configured(email?.imap_password_configured)}</Descriptions.Item>
              <Descriptions.Item label="SMTP 主机">{email?.smtp_host || '—'}</Descriptions.Item>
              <Descriptions.Item label="SMTP 端口">{email?.smtp_port ?? '—'}</Descriptions.Item>
              <Descriptions.Item label="SMTP 账号">{email?.smtp_user || '未填写'}</Descriptions.Item>
              <Descriptions.Item label="发件人">{email?.smtp_from || '未填写'}</Descriptions.Item>
              <Descriptions.Item label="SMTP 授权码">{configured(email?.smtp_password_configured)}</Descriptions.Item>
            </Descriptions>
          </Card>
          <Card title="模型" className="settings-card">
            <Descriptions column={2} bordered size="small">
              <Descriptions.Item label="服务">{ai?.provider || '—'}</Descriptions.Item>
              <Descriptions.Item label="模型">{ai?.model || '—'}</Descriptions.Item>
              <Descriptions.Item label="接口地址">{ai?.base_url || '—'}</Descriptions.Item>
              <Descriptions.Item label="API Key">{configured(ai?.api_key_configured)}</Descriptions.Item>
            </Descriptions>
          </Card>
        </div>
      </Spin>
    </div>
  )
}

function configured(value?: boolean) {
  if (value) return <Tag color="success">已配置</Tag>
  return <Tag>未配置</Tag>
}
