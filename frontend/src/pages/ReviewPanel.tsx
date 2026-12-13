import { useEffect, useState } from 'react'
import { Alert, App, Button, Empty, Input, Modal, Pagination, Space, Spin, Tabs, Tag } from 'antd'
import {
  formatTime,
  listPendingReviews,
  listRejectedReviews,
  approveReview,
  rejectReview,
  reopenReview,
  type ReviewListItem,
} from '@/api'
import './ReviewPanel.less'

const { TextArea } = Input
const REVIEWER_KEY = 'email-ai-reviewer'

export default function ReviewPanel() {
  const { message } = App.useApp()
  const [tab, setTab] = useState<'pending' | 'rejected'>('pending')
  const [page, setPage] = useState(1)
  const [pageSize] = useState(20)
  const [total, setTotal] = useState(0)
  const [items, setItems] = useState<ReviewListItem[]>([])
  const [contents, setContents] = useState<Record<string, string>>({})
  const [loading, setLoading] = useState(false)
  const [reviewer, setReviewer] = useState(() => localStorage.getItem(REVIEWER_KEY) || '客服')
  const [actingId, setActingId] = useState<string>()
  const [confirming, setConfirming] = useState<ReviewListItem>()
  const [rejecting, setRejecting] = useState<ReviewListItem>()
  const [reason, setReason] = useState('')
  const [reopening, setReopening] = useState<ReviewListItem>()

  async function load(nextTab = tab, nextPage = page) {
    setLoading(true)
    try {
      const data = nextTab === 'pending'
        ? await listPendingReviews(nextPage, pageSize)
        : await listRejectedReviews(nextPage, pageSize)
      setItems(data.items)
      setTotal(data.total)
      const next: Record<string, string> = {}
      data.items.forEach((item) => {
        next[item.review.id] = item.draft.content
      })
      setContents(next)
    } catch {
      setItems([])
      setTotal(0)
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    void load(tab, page)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [tab, page])

  function updateReviewer(value: string) {
    setReviewer(value)
    localStorage.setItem(REVIEWER_KEY, value)
  }

  async function onApprove() {
    if (!confirming) return
    const content = contents[confirming.review.id] ?? confirming.draft.content
    const dirty = content !== confirming.draft.content
    setActingId(confirming.review.id)
    try {
      await approveReview(confirming.review.id, {
        reviewer,
        modified_content: content,
        comment: dirty ? '审核时修改了正文' : '',
      })
      message.success('已通过并发送')
      setConfirming(undefined)
      await load()
    } catch {
      // 拦截器已提示。若提示邮件已发出，不要在这里自动重试。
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
    setActingId(rejecting.review.id)
    try {
      await rejectReview(rejecting.review.id, { reviewer, comment: reason.trim() })
      message.success('已拒绝，这封邮件可以重新处理')
      setRejecting(undefined)
      setReason('')
      await load()
    } catch {
      // 拦截器已提示
    } finally {
      setActingId(undefined)
    }
  }

  async function onReopen() {
    if (!reopening) return
    const content = contents[reopening.review.id] ?? reopening.draft.content
    setActingId(reopening.review.id)
    try {
      await reopenReview(reopening.review.id, content)
      message.success('已退回待审核，没有重新调用模型')
      setReopening(undefined)
      setTab('pending')
      setPage(1)
      if (tab === 'pending' && page === 1) await load('pending', 1)
    } catch {
      // 拦截器已提示
    } finally {
      setActingId(undefined)
    }
  }

  const confirmingContent = confirming ? contents[confirming.review.id] ?? confirming.draft.content : ''
  const confirmingDirty = confirming ? confirmingContent !== confirming.draft.content : false

  return (
    <div className="review-panel">
      <div className="page-header">
        <div>
          <div className="page-title">审核工作台</div>
          <div className="page-desc">通过后才会调用 SMTP。收件人始终取来信发件人地址，页面不能改。</div>
        </div>
        <Input
          style={{ width: 180 }}
          addonBefore="审核人"
          value={reviewer}
          maxLength={128}
          onChange={(event) => updateReviewer(event.target.value)}
        />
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
        onChange={(key) => {
          setTab(key as 'pending' | 'rejected')
          setPage(1)
        }}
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
        <p>将发送至：<strong>{confirming?.email.reply_to || '无法解析地址'}</strong></p>
        <p>主题：Re: {confirming?.email.subject || '(无主题)'}</p>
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
                const value = contents[item.review.id] ?? item.draft.content
                const dirty = value !== item.draft.content
                return (
                  <article className="review-card" key={item.review.id}>
                    <div className="review-card-head">
                      <div>
                        <div className="card-title">{item.email.subject || '(无主题)'}</div>
                        <div className="card-meta">
                          {item.email.sender || '未知发件人'} · 回复至 {item.email.reply_to || '无法解析'} · {formatTime(item.email.received_at)}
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
                              disabled={!item.email.reply_to || !value.trim()}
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
                      <div className="reject-reason">拒绝理由：{item.review.comment || '—'}</div>
                    )}
                    <div className="origin">{item.email.body_text || '没有正文'}</div>
                    {item.draft.context_sources && item.draft.context_sources.length > 0 && (
                      <div className="sources">
                        {item.draft.context_sources.map((source) => (
                          <Tag key={`${source.type}-${source.id}`}>{source.id} {source.title}</Tag>
                        ))}
                      </div>
                    )}
                    <TextArea
                      value={value}
                      autoSize={{ minRows: 6, maxRows: 12 }}
                      onChange={(event) =>
                        setContents((current) => ({ ...current, [item.review.id]: event.target.value }))
                      }
                    />
                  </article>
                )
              })
            )}
          </Spin>
        </div>
        {total > pageSize && (
          <Pagination
            className="review-pager"
            current={page}
            pageSize={pageSize}
            total={total}
            onChange={setPage}
            showTotal={(count) => `共 ${count} 条`}
          />
        )}
      </div>
    )
  }
}
