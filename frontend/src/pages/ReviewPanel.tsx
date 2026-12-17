import { useEffect, useState } from 'react'
import { Alert, App, Button, Empty, Input, Modal, Space, Spin, Tabs } from 'antd'
import { approveReview, fetchPendingReviews, fetchRejectedReviews, rejectReview, reopenReview } from '../api'
import { errorText, type ReviewQueueItem } from '../api/types'
import './ReviewPanel.less'

const { TextArea } = Input

function replyAddress(sender?: string | null) {
  if (!sender) return ''
  const matched = sender.match(/<([^>]+)>/)
  const address = (matched ? matched[1] : sender).trim()
  return address.includes('@') ? address : ''
}

export default function ReviewPanel() {
  const { message } = App.useApp()
  const [tab, setTab] = useState<'pending' | 'rejected'>('pending')
  const [items, setItems] = useState<ReviewQueueItem[]>([])
  const [contents, setContents] = useState<Record<string, string>>({})
  const [loading, setLoading] = useState(false)
  const [actingId, setActingId] = useState<string>()
  const [confirming, setConfirming] = useState<ReviewQueueItem>()
  const [rejecting, setRejecting] = useState<ReviewQueueItem>()
  const [reason, setReason] = useState('')
  const [reopening, setReopening] = useState<ReviewQueueItem>()

  async function load(nextTab = tab) {
    setLoading(true)
    try {
      const data = (
        nextTab === 'pending' ? await fetchPendingReviews() : await fetchRejectedReviews()
      ).data as ReviewQueueItem[]
      setItems(data)
      const next: Record<string, string> = {}
      data.forEach((item) => {
        next[item.id] = item.draft_content ?? ''
      })
      setContents(next)
    } catch (error) {
      message.error(errorText(error, '加载审核列表失败'))
      setItems([])
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    void load(tab)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [tab])

  async function onApprove() {
    if (!confirming) return
    const content = contents[confirming.id] ?? confirming.draft_content ?? ''
    const dirty = content !== (confirming.draft_content ?? '')
    setActingId(confirming.id)
    try {
      await approveReview(confirming.id, {
        modified_content: dirty ? content : undefined,
        comment: dirty ? '审核时修改了正文' : '',
      })
      message.success('已通过并发送')
      setConfirming(undefined)
      await load()
    } catch (error) {
      message.error(errorText(error, '发送失败'))
    } finally {
      setActingId(undefined)
    }
  }

  async function onReject() {
    if (!rejecting) return
    if (!reason.trim()) {
      message.warning('请填写拒绝理由')
      return
    }
    setActingId(rejecting.id)
    try {
      await rejectReview(rejecting.id, reason.trim())
      message.success('已拒绝，这封邮件可以重新处理')
      setRejecting(undefined)
      setReason('')
      await load()
    } catch (error) {
      message.error(errorText(error, '拒绝失败'))
    } finally {
      setActingId(undefined)
    }
  }

  async function onReopen() {
    if (!reopening) return
    const content = contents[reopening.id] ?? reopening.draft_content ?? ''
    setActingId(reopening.id)
    try {
      await reopenReview(reopening.id, { content })
      message.success('已退回待审核，没有重新调用模型')
      setReopening(undefined)
      setTab('pending')
      if (tab === 'pending') await load('pending')
    } catch (error) {
      message.error(errorText(error, '重新打开失败'))
    } finally {
      setActingId(undefined)
    }
  }

  const confirmingContent = confirming ? contents[confirming.id] ?? confirming.draft_content ?? '' : ''
  const confirmingDirty = confirming ? confirmingContent !== (confirming.draft_content ?? '') : false
  const confirmingAddress = replyAddress(confirming?.email_sender)

  return (
    <div className="review-panel">
      <div className="page-header">
        <div>
          <div className="page-title">审核工作台</div>
          <div className="page-desc">通过后才会调用 SMTP。收件人取来信发件人地址，页面不能改。</div>
        </div>
      </div>
      <Alert
        type="info"
        showIcon
        message="待审核里的草稿还没发出去。拒绝后回到邮件列表，可以重新处理；在已拒绝里重新打开则只改草稿，不重跑模型。"
        style={{ marginBottom: 12 }}
      />
      <Tabs
        className="fill-tabs"
        activeKey={tab}
        onChange={(key) => setTab(key as 'pending' | 'rejected')}
        items={[
          { key: 'pending', label: '待审核', children: renderList('pending') },
          { key: 'rejected', label: '已拒绝', children: renderList('rejected') },
        ]}
      />

      <Modal
        title={confirmingDirty ? '修改后通过并发送' : '通过并发送'}
        open={Boolean(confirming)}
        okText="确认发送"
        confirmLoading={Boolean(actingId)}
        onOk={onApprove}
        onCancel={() => setConfirming(undefined)}
      >
        <p>将发送至：<strong>{confirmingAddress || '无法解析地址'}</strong></p>
        <p>主题：Re: {confirming?.email_subject || '(无主题)'}</p>
        <p>发送后状态变为已发送，不能撤回。</p>
      </Modal>

      <Modal
        title="拒绝这封草稿"
        open={Boolean(rejecting)}
        okText="确认拒绝"
        okButtonProps={{ disabled: !reason.trim(), danger: true }}
        confirmLoading={Boolean(actingId)}
        onOk={onReject}
        onCancel={() => {
          setRejecting(undefined)
          setReason('')
        }}
      >
        <TextArea
          rows={4}
          value={reason}
          placeholder="必须填写理由"
          maxLength={2000}
          onChange={(event) => setReason(event.target.value)}
        />
      </Modal>

      <Modal
        title="重新打开"
        open={Boolean(reopening)}
        okText="退回待审核"
        confirmLoading={Boolean(actingId)}
        onOk={onReopen}
        onCancel={() => setReopening(undefined)}
      >
        <p>草稿会回到待审核队列。这一步不调用模型，也不会发送。</p>
      </Modal>
    </div>
  )

  function renderList(kind: 'pending' | 'rejected') {
    return (
      <div className="review-pane">
        <div className="review-scroll">
          <Spin spinning={loading}>
            {items.length === 0 && !loading ? (
              <Empty description={kind === 'pending' ? '没有待审核的草稿' : '没有已拒绝的记录'} />
            ) : (
              items.map((item) => {
                const value = contents[item.id] ?? item.draft_content ?? ''
                const dirty = value !== (item.draft_content ?? '')
                const address = replyAddress(item.email_sender)
                return (
                  <article className="review-card" key={item.id}>
                    <div className="review-card-head">
                      <div>
                        <div className="card-title">{item.email_subject || '(无主题)'}</div>
                        <div className="card-meta">
                          {item.email_sender || '未知发件人'} · 回复至 {address || '无法解析'}
                        </div>
                      </div>
                      <Space>
                        {kind === 'pending' ? (
                          <>
                            <Button danger onClick={() => { setReason(''); setRejecting(item) }}>
                              拒绝
                            </Button>
                            <Button
                              type="primary"
                              disabled={!address || !value.trim()}
                              onClick={() => setConfirming(item)}
                            >
                              {dirty ? '修改后通过并发送' : '通过并发送'}
                            </Button>
                          </>
                        ) : (
                          <Button type="primary" onClick={() => setReopening(item)}>
                            重新打开
                          </Button>
                        )}
                      </Space>
                    </div>
                    {kind === 'rejected' && (
                      <div className="reject-reason">拒绝理由：{item.comment || '—'}</div>
                    )}
                    <TextArea
                      value={value}
                      autoSize={{ minRows: 6, maxRows: 12 }}
                      onChange={(event) =>
                        setContents((current) => ({ ...current, [item.id]: event.target.value }))
                      }
                    />
                  </article>
                )
              })
            )}
          </Spin>
        </div>
      </div>
    )
  }
}
