import { useEffect, useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { ArrowLeftOutlined } from '@ant-design/icons'
import { Alert, App, Button, Input, Space, Tag } from 'antd'
import {
  EMAIL_STATUS,
  INTENT_TYPE,
  formatTime,
  getEmail,
  processEmail,
  updateDraft,
  type EmailDetail as EmailDetailData,
} from '@/api'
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
  const [detail, setDetail] = useState<EmailDetailData>()
  const [content, setContent] = useState('')
  const [loading, setLoading] = useState(false)
  const [saving, setSaving] = useState(false)
  const [generating, setGenerating] = useState(false)

  async function load() {
    setLoading(true)
    try {
      const data = await getEmail(id)
      setDetail(data)
      setContent(data.draft?.content ?? '')
    } catch {
      setDetail(undefined)
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    if (id) void load()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id])

  const email = detail?.email
  const draft = detail?.draft
  const review = detail?.review
  const canGenerate = email?.status === 'pending' || email?.status === 'rejected'
  const canSave = Boolean(draft) && email?.status !== 'sent'

  async function onGenerate() {
    setGenerating(true)
    try {
      await processEmail(id)
      message.success('草稿已生成，等待审核')
      await load()
    } catch {
      await load()
    } finally {
      setGenerating(false)
    }
  }

  async function onSave() {
    if (!draft) return
    setSaving(true)
    try {
      await updateDraft(draft.id, content)
      message.success('草稿已保存')
      await load()
    } catch {
      // 拦截器已提示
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
      {review?.action === 'rejected' && (
        <Alert type="warning" showIcon message="审核已拒绝" description={review.comment || '未填写理由'} style={{ marginBottom: 12 }} />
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
                {draft ? `版本 v${draft.version} · ${draft.model_used} · ${draft.tokens_used} tokens` : '还没有草稿'}
              </div>
            </div>
            <Button disabled={!canSave} loading={saving} onClick={onSave}>
              保存草稿
            </Button>
          </div>
          {draft?.context_sources && draft.context_sources.length > 0 && (
            <div className="sources">
              {draft.context_sources.map((item) => (
                <Tag key={`${item.type}-${item.id}`}>{item.id ? `${item.id} ${item.title || ''}` : item.title}</Tag>
              ))}
            </div>
          )}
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
