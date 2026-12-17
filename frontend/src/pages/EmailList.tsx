import { useEffect, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { App, Button, Popconfirm, Select, Space, Table, Tag } from 'antd'
import type { TableProps } from 'antd'
import { fetchEmails, processEmail, syncEmails } from '../api'
import { EMAIL_STATUS, INTENT_TYPE, errorText, formatTime, type EmailDTO, type EmailStatus } from '../api/types'
import './EmailList.less'

const STATUS_OPTIONS = (Object.keys(EMAIL_STATUS) as EmailStatus[]).map((key) => ({
  value: key,
  label: EMAIL_STATUS[key].text,
}))

export default function EmailList() {
  const { message } = App.useApp()
  const navigate = useNavigate()
  const wrapRef = useRef<HTMLDivElement>(null)
  const [rows, setRows] = useState<EmailDTO[]>([])
  const [total, setTotal] = useState(0)
  const [page, setPage] = useState(1)
  const [pageSize, setPageSize] = useState(20)
  const [status, setStatus] = useState<string>()
  const [loading, setLoading] = useState(false)
  const [syncing, setSyncing] = useState(false)
  const [processingId, setProcessingId] = useState<string>()
  const [tableY, setTableY] = useState(360)

  async function load(nextPage = page, nextSize = pageSize, nextStatus = status) {
    setLoading(true)
    try {
      const data = (await fetchEmails({
        status: nextStatus,
        page: nextPage,
        page_size: nextSize,
      })).data as EmailDTO[]
      setRows(data)
      // 列表接口只返回当前页，没有 total。本页满员时多留 1，分页器才能翻到下一页。
      setTotal(
        data.length === nextSize
          ? nextPage * nextSize + 1
          : (nextPage - 1) * nextSize + data.length,
      )
    } catch (error) {
      message.error(errorText(error, '加载邮件失败'))
      setRows([])
      setTotal(0)
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    void load(page, pageSize, status)
    // 分页和筛选变化时重新拉取。load 读取的就是这三项。
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [page, pageSize, status])

  useEffect(() => {
    const el = wrapRef.current
    if (!el) return
    const measure = () => {
      const thead = el.querySelector('.ant-table-thead')?.clientHeight ?? 47
      const pager = el.querySelector('.ant-pagination')?.clientHeight ?? 32
      setTableY(Math.max(160, el.clientHeight - thead - pager - 24))
    }
    const observer = new ResizeObserver(measure)
    observer.observe(el)
    measure()
    return () => observer.disconnect()
  }, [rows.length, total])

  async function onSync() {
    setSyncing(true)
    try {
      const result = await syncEmails()
      const saved = (result.data ?? []) as EmailDTO[]
      message.success(`同步完成，新入库 ${saved.length} 封`)
      if (page !== 1) setPage(1)
      else await load(1, pageSize, status)
    } catch (error) {
      message.error(errorText(error, '同步失败'))
    } finally {
      setSyncing(false)
    }
  }

  async function onProcess(id: string) {
    setProcessingId(id)
    try {
      await processEmail(id)
      message.success('草稿已生成，去审核工作台确认后再发送')
      await load()
    } catch (error) {
      message.error(errorText(error, '处理失败'))
      await load()
    } finally {
      setProcessingId(undefined)
    }
  }

  const columns: TableProps<EmailDTO>['columns'] = [
    {
      title: '主题',
      dataIndex: 'subject',
      ellipsis: true,
      render: (value: string, row) => (
        <Button type="link" className="subject-link" onClick={() => navigate(`/emails/${row.id}`)}>
          {value || '(无主题)'}
        </Button>
      ),
    },
    { title: '发件人', dataIndex: 'sender', width: 220, ellipsis: true, render: (value: string) => value || '—' },
    { title: '接收时间', dataIndex: 'received_at', width: 160, render: (value: string | null) => formatTime(value) },
    {
      title: '状态',
      dataIndex: 'status',
      width: 110,
      render: (value: EmailStatus) => {
        const meta = EMAIL_STATUS[value]
        return <Tag color={meta?.color}>{meta?.text || value}</Tag>
      },
    },
    {
      title: '意图',
      dataIndex: 'intent',
      width: 150,
      render: (_value, row) => {
        if (!row.intent) return '—'
        const meta = INTENT_TYPE[row.intent]
        return (
          <Tag color={meta.color}>
            {meta.text} {Math.round((row.intent_confidence || 0) * 100)}%
          </Tag>
        )
      },
    },
    {
      title: '操作',
      key: 'actions',
      width: 180,
      render: (_value, row) => (
        <Space size={0}>
          <Button type="link" onClick={() => navigate(`/emails/${row.id}`)}>
            详情
          </Button>
          {row.status === 'pending' && (
            <Button type="link" loading={processingId === row.id} onClick={() => onProcess(row.id)}>
              处理
            </Button>
          )}
          {row.status === 'rejected' && (
            <Popconfirm
              title="重新处理这封邮件？"
              description="会再跑一遍模型，生成新草稿和新的审核记录。旧记录保留。"
              onConfirm={() => onProcess(row.id)}
            >
              <Button type="link" loading={processingId === row.id}>
                重新处理
              </Button>
            </Popconfirm>
          )}
        </Space>
      ),
    },
  ]

  return (
    <div className="email-list">
      <div className="page-header">
        <div>
          <div className="page-title">邮件列表</div>
          <div className="page-desc">同步 163 未读邮件，按 UID 去重后入库</div>
        </div>
        <Space>
          <Select
            allowClear
            placeholder="全部状态"
            style={{ width: 140 }}
            options={STATUS_OPTIONS}
            value={status}
            onChange={(value) => {
              setStatus(value)
              setPage(1)
            }}
          />
          <Button type="primary" loading={syncing} onClick={onSync}>
            同步邮件
          </Button>
        </Space>
      </div>
      <div className="table-card" ref={wrapRef}>
        <Table<EmailDTO>
          rowKey="id"
          size="middle"
          columns={columns}
          dataSource={rows}
          loading={loading}
          scroll={{ y: tableY }}
          pagination={{
            current: page,
            pageSize,
            total,
            showSizeChanger: true,
            showTotal: () =>
              rows.length === pageSize ? `本页 ${rows.length} 封，后面可能还有` : `本页 ${rows.length} 封`,
            onChange: (nextPage, nextSize) => {
              setPage(nextPage)
              setPageSize(nextSize)
            },
          }}
        />
      </div>
    </div>
  )
}
