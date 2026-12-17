import { useEffect, useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { ArrowLeftOutlined } from '@ant-design/icons'
import { Alert, App, Button, Input, Space, Tag } from 'antd'
import { fetchEmail, processEmail, updateDraft } from '../api'
import { EMAIL_STATUS, INTENT_TYPE, errorText, formatTime, type EmailDTO } from '../api/types'
import './EmailDetail.less'

const { TextArea } = Input

function formatRecipients(value?: string[] | string) {
  if (!value) return '—'
  return Array.isArray(value) ? value.join(', ') || '—' : value
}

export default function EmailDetail() {
  const { id = '' } = useParams()
  const navigate = useNavigate()
  const { message } = App.useApp()
  const [email, setEmail] = useState<EmailDTO>()
  const [content, setContent] = useState('')
  const [loading, setLoading] = useState(false)
  const [saving, setSaving] = useState(false)
  const [generating, setGenerating] = useState(false)

  async function load() {
    setLoading(true)
    try {
      const data = (await fetchEmail(id)).data as EmailDTO
      setEmail(data)
      setContent(data.draft_content ?? '')
    } catch (error) {
      message.error(errorText(error, '加载邮件失败'))
      setEmail(undefined)
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    if (id) void load()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id])

  const draftId = email?.draft_id
  const canGenerate = email?.status === 'pending' || email?.status === 'rejected'
  const canSave = Boolean(draftId) && email?.status !== 'sent'

  async function onGenerate() {
    setGenerating(true)
    try {
      await processEmail(id)
      message.success('草稿已生成，等待审核')
      await load()
    } catch (error) {
      message.error(errorText(error, '处理失败'))
      await load()
    } finally {
      setGenerating(false)
    }
  }

  async function onSave() {
    if (!draftId) return
    setSaving(true)
    try {
      await updateDraft(draftId, content)
      message.success('草稿已保存')
      await load()
    } catch (error) {
      message.error(errorText(error, '保存失败'))
    } finally {
      setSaving(false)
    }
  }

  return (
    <div className="email-detail">
      <div className="page-header">
        <Space>
          <Button icon={<ArrowLeftOutlined />} onClick={() => navigate('/emails')}>
            返回
          </Button>
          <div>
            <div className="page-title">{email?.subject || (loading ? '加载中' : '(无主题)')}</div>
            <div className="page-desc">{email ? `${email.sender || '未知发件人'} · ${formatTime(email.received_at)}` : ' '}</div>
          </div>
        </Space>
        <Space>
          {email && <Tag color={EMAIL_STATUS[email.status]?.color}>{EMAIL_STATUS[email.status]?.text}</Tag>}
          {email?.intent && (
            <Tag color={INTENT_TYPE[email.intent].color}>
              {INTENT_TYPE[email.intent].text} {Math.round(email.intent_confidence * 100)}%
            </Tag>
          )}
          {canGenerate && (
            <Button type="primary" loading={generating} onClick={onGenerate}>
              {email?.status === 'rejected' ? '重新处理' : '生成草稿'}
            </Button>
          )}
        </Space>
      </div>

      {email?.status === 'processing' && <Alert type="info" showIcon message="正在生成草稿" style={{ marginBottom: 12 }} />}
      {email?.status === 'rejected' && (
        <Alert type="warning" showIcon message="审核已拒绝" description="拒绝理由在审核工作台的已拒绝列表里" style={{ marginBottom: 12 }} />
      )}

      <div className="detail-columns">
        <section className="pane">
          <div className="pane-title">来信正文</div>
          <div className="meta">收件人 {formatRecipients(email?.recipients)} · 回复地址 {email?.reply_to || '无法解析'}</div>
          <div className="pane-body mail-body">{email?.body_text || (loading ? '' : '这封邮件没有可显示的正文')}</div>
        </section>
        <section className="pane">
          <div className="pane-head">
            <div>
              <div className="pane-title">回复草稿</div>
              <div className="meta">
                {draftId ? '已有草稿，保存会使版本号加 1' : '还没有草稿'}
              </div>
            </div>
            <Button disabled={!canSave} loading={saving} onClick={onSave}>
              保存草稿
            </Button>
          </div>
          <TextArea
            className="draft-input"
            value={content}
            disabled={!canSave}
            placeholder="生成草稿后可以在这里修改。保存会使版本号加 1，不会发送。"
            onChange={(event) => setContent(event.target.value)}
          />
        </section>
      </div>
    </div>
  )
}
