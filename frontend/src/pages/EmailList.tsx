// ============================================================================
// 邮件列表页
//
// 整个系统的主入口，做四件事：
//   1. 展示数据库里已经同步下来的邮件（不是实时去 IMAP 拉）
//   2. 「同步邮件」按钮：触发后端走一次 IMAP 拉取
//   3. 「处理」按钮：触发后端跑完整的 LangGraph 流程（意图识别 → 生成草稿）
//   4. 点行进入详情页
//
// 布局：标题行固定在顶部，表格吃掉剩余高度，只有表体内部滚动。
// 高度预算的推导见 styles/variables.less 的 @table-chrome-height 注释。
// ============================================================================

import { useEffect, useState } from 'react'
import { Table, Tag, Button, Space, message } from 'antd'
import { SyncOutlined, PlayCircleOutlined } from '@ant-design/icons'
import { useNavigate } from 'react-router-dom'
import { fetchEmails, syncEmails, processEmail } from '../api'
import './EmailList.less'

// ---------------------------------------------------------------------------
// 状态 → Tag 颜色 / 中文名 的映射表
//
// 这两个表放在组件外面有两个原因：
//   1. 它们是纯静态数据，放组件里每次渲染都会重新创建对象，
//      Table 的 columns 依赖它，会触发不必要的重渲染。
//   2. 状态值来自后端的 EmailStatus 枚举，集中在一处便于跟后端对齐。
//
// 颜色走 antd 的预设色名（不是十六进制值），
// 因为 Tag 的 color 属性收到预设名时会连带生成配套的浅底深字，
// 手写十六进制反而要自己配背景色和边框色。
//
// 'processing' 是 antd 特有的一个值，会渲染成带呼吸动画的蓝色圆点，
// 正好用来表达「后端正在跑流程」这个中间态。
// ---------------------------------------------------------------------------
const statusColors: Record<string, string> = {
  pending: 'default',      // 灰：刚同步下来，还没跑过 AI
  processing: 'processing',// 蓝 + 动画：流程执行中
  draft_ready: 'blue',     // 蓝：草稿已生成，等人审核
  reviewed: 'cyan',        // 青：审核通过，还没发出去
  sent: 'green',           // 绿：终态，已发送
  rejected: 'red',         // 红：被驳回，可以重新处理
  ignored: 'purple',       // 紫：跳过不处理（如垃圾邮件）
}

// 中文标签单独一张表，而不是塞进颜色表里做成对象：
// 两张扁平表的查找都是 O(1)，写起来也比 Record<string, {color, label}> 省事。
const statusLabels: Record<string, string> = {
  pending: '待处理',
  processing: '处理中',
  draft_ready: '待审核',
  reviewed: '已审核',
  sent: '已发送',
  rejected: '已拒绝',
  ignored: '已忽略',
}

// 意图类型的配色。跟状态色分开，因为两者语义无关：
// 状态表达「流程走到哪一步」，意图表达「这封邮件要干什么」。
const intentColors: Record<string, string> = {
  doc_search: 'blue',   // 要查文档
  bug_track: 'orange',  // 要查 BUG
  general: 'green',     // 普通沟通
  unknown: 'default',   // 模型没判断出来
}

// ---------------------------------------------------------------------------
// 表格滚动高度。
//
// antd 的 scroll.y 会被 rc-table 原样赋给表体容器的 style.maxHeight，
// 所以这里可以传一个 CSS 表达式字符串而不只是数字。
//
//   calc(100vh - var(--table-chrome-height))
//       视口高度减去表格外所有固定高度
//   max(var(--table-body-min-height), ...)
//       窗口拉得很矮时兜住一个最小可读高度，
//       否则 calc 结果为负，表体直接消失
//
// 两个 var() 的值来自 styles/global.less 里的 :root 声明，
// 而 :root 里引用的又是 styles/variables.less 的 Less 变量。
// 这样高度预算只有一处定义：改了 @content-padding 之类的布局尺寸，
// 表格的滚动高度会自动重算，不需要回来同步这里的数字。
//
// 预算的构成明细写在 variables.less 的 @table-chrome-height 处，
// 大意是「顶栏 + Content 内外边距 + 页面标题行 + 表头 + 分页器 + 余量」。
// 余量是必需的：字体渲染差异、Tag 的行高、亚像素舍入都可能多出几像素，
// 刚好溢出 1px 就会触发 body 滚动条，整套「整页不滚动」的布局随之失效。
// ---------------------------------------------------------------------------
const TABLE_SCROLL_Y = 'max(var(--table-body-min-height), calc(100vh - var(--table-chrome-height)))'

export default function EmailList() {
  // 表格数据。类型用 any[]：后端 DTO 字段较多且还在演进，
  // 这里只用到其中 6 个字段，先不强约束，等接口稳定后再补 interface。
  const [data, setData] = useState<any[]>([])
  // 列表整体的加载态，同时用于 Table 的骨架和「同步邮件」按钮的转圈
  const [loading, setLoading] = useState(false)
  // 单独记录「正在跑 AI 流程」的那一行 id。
  // 不能复用 loading：重跑流程要串行调两次大模型（意图识别 + 草稿生成），
  // 可能几十秒，如果整表都进 loading 态，用户会以为页面卡死了，
  // 而且没法同时看别的行。只让被点的那一行按钮转圈，体验更清楚。
  const [processingId, setProcessingId] = useState<string | null>(null)
  const navigate = useNavigate()

  // -------------------------------------------------------------------------
  // 拉取邮件列表。
  //
  // 用 try/finally 而不是 try/catch：
  //   api/index.ts 的响应拦截器已经把业务失败转成了 reject，
  //   这里如果 catch 掉就只剩静默失败。不 catch 的话错误会往上冒，
  //   loadData 的调用方（useEffect / handleSync）各自决定怎么提示。
  //   finally 保证无论成功失败，转圈一定会停——
  //   漏掉这一句的后果是接口报错后 loading 永远为 true，页面卡死在骨架屏。
  // -------------------------------------------------------------------------
  const loadData = async () => {
    setLoading(true)
    try {
      const res: any = await fetchEmails()
      // res.data 是统一响应体 Result 里的 data 字段（不是 axios 的 response.data，
      // 那一层已经被拦截器剥掉了）。后端返回 null 时兜成空数组，
      // 否则 Table 拿到 null 会抛错。
      setData(res.data || [])
    } finally {
      setLoading(false)
    }
  }

  // 首次挂载时加载一次。依赖数组为空，
  // 否则每次渲染都会重新请求，形成「请求→setState→渲染→请求」的死循环。
  useEffect(() => { loadData() }, [])

  // -------------------------------------------------------------------------
  // 手动触发 IMAP 同步。
  //
  // 这一步只是「把邮件从 163 邮箱抓进数据库」，不跑 AI。
  // 两个动作拆开是有意的：同步很快（几百毫秒到几秒），
  // 处理很慢（几十秒），合成一个按钮会让用户没法先看一眼抓到了什么。
  //
  // 同步成功后必须重新 loadData——新邮件是后端直接写库的，
  // 前端的 data 状态不会自动更新。
  // -------------------------------------------------------------------------
  const handleSync = async () => {
    try {
      const res: any = await syncEmails()
      // 优先用后端返回的 message（里面会写「本次新增 N 封」），
      // 后端没给就用兜底文案。
      message.success(res.message || '同步完成')
      loadData()
    } catch {
      // 同步失败的常见原因是 163 返回 Unsafe Login（授权码过期或没开 IMAP），
      // 具体原因后端会记日志，前端只给一个通用提示，避免把服务器细节直接抛给用户。
      message.error('同步失败')
    }
  }

  // -------------------------------------------------------------------------
  // 对单封邮件跑完整流程。
  //
  // 后端会走 LangGraph：读取状态 → 意图识别 → 按意图取上下文 → 生成草稿
  // → 落库 → 自动创建待审核记录。所以成功之后提示语要明确告诉用户
  // 下一步去哪看，否则用户会停在列表页不知道草稿已经生成了。
  // -------------------------------------------------------------------------
  const handleProcess = async (id: string) => {
    setProcessingId(id)
    try {
      await processEmail(id)
      message.success('处理完成，草稿已生成，请到审核工作台查看')
      loadData()
    } catch (e: any) {
      // e.message 来自拦截器包装的业务错误（比如「邮件不存在」「DeepSeek 调用失败」），
      // 是有信息量的，直接展示给用户比一句「处理失败」有用得多。
      message.error(e?.message || '处理失败')
    } finally {
      // 无论成功失败都要清掉，否则这一行的按钮会永远转圈
      setProcessingId(null)
    }
  }

  // -------------------------------------------------------------------------
  // 表格列定义。
  //
  // width 的分配策略：主题列不设 width（让它吃掉所有剩余宽度）+ ellipsis: true，
  // 其余列都固定宽度。这样窗口变宽时只有主题列伸缩，
  // 状态/意图/时间这些短内容不会被拉得很散。
  //
  // 放在组件内部（而不是组件外）是因为 render 里要用到
  // processingId、navigate、handleProcess 这些闭包变量。
  // -------------------------------------------------------------------------
  const columns = [
    {
      title: '主题',
      dataIndex: 'subject',
      key: 'subject',
      // 邮件主题可能很长，ellipsis 会截断成一行并加 title 属性，
      // 鼠标悬停能看到全文，比换行撑高整行要好。
      ellipsis: true,
    },
    { title: '发件人', dataIndex: 'sender', key: 'sender', width: 200 },
    {
      title: '状态',
      dataIndex: 'status',
      key: 'status',
      width: 120,
      // 映射表里查不到时兜底：颜色用 default、文字用原始值。
      // 后端加了新状态而前端忘了更新映射表时，
      // 至少能显示出英文枚举名，而不是渲染成空白。
      render: (s: string) => (
        <Tag color={statusColors[s] || 'default'}>{statusLabels[s] || s}</Tag>
      ),
    },
    {
      title: '意图',
      dataIndex: 'intent',
      key: 'intent',
      width: 120,
      // intent 为 null 表示还没跑过意图识别，显示 '-' 而不是空 Tag
      render: (s: string) => (s ? <Tag color={intentColors[s] || 'default'}>{s}</Tag> : '-'),
    },
    { title: '接收时间', dataIndex: 'received_at', key: 'received_at', width: 180 },
    {
      title: '操作',
      key: 'action',
      width: 180,
      // 第一个参数是这一列的 dataIndex 值，操作列没有 dataIndex，用 _ 占位。
      // 类型写 unknown 而不是 any：这个值确实用不到，
      // unknown 能在误用时被 tsc 拦下来。
      render: (_: unknown, record: any) => (
        // -----------------------------------------------------------------
        // stopPropagation 是这一列能用的前提。
        //
        // 下面 onRow 给整行绑了「点击进详情」，事件会从按钮冒泡到 tr。
        // 不阻止的话，点「处理」会同时触发页面跳转到详情页，
        // 而流程要跑几十秒，用户被莫名其妙带走、还看不到进度。
        //
        // 绑在 Space 上而不是每个 Button 上：Space 渲染成一个 div
        // 包住了这一列的所有按钮，在容器上拦一次就够了，
        // 新增按钮时也只需这一处拦截，不用逐个补。
        // -----------------------------------------------------------------
        <Space onClick={(e) => e.stopPropagation()}>
          <Button type="link" onClick={() => navigate(`/emails/${record.id}`)}>
            详情
          </Button>
          {/* 只有这两种状态可以（重新）处理：
                pending  —— 新邮件，还没跑过
                rejected —— 被驳回，允许重跑 AI 或人工改写后再来
              其余状态不显示按钮：processing 正在跑、draft_ready/reviewed 已有草稿、
              sent 是终态。给它们显示按钮只会诱导用户制造重复草稿。
              rejected 时文案换成「重新处理」，让「这是第二次跑」这件事显而易见。 */}
          {(record.status === 'pending' || record.status === 'rejected') && (
            <Button
              type="link"
              icon={<PlayCircleOutlined />}
              // 用 processingId 精确匹配当前行，别的行不受影响
              loading={processingId === record.id}
              // loading 为 true 时 antd 会自动禁用按钮，不需要再写 disabled，
              // 这样天然防住了「连点两次跑两遍流程」。
              onClick={() => handleProcess(record.id)}
            >
              {record.status === 'rejected' ? '重新处理' : '处理'}
            </Button>
          )}
        </Space>
      ),
    },
  ]

  return (
    // flex 列布局：标题行固定，表格占满剩余高度并在表体内部滚动
    <div className="email-list-page">
      <div className="email-list-page__header">
        <h2 className="email-list-page__title">邮件列表</h2>
        {/* loading 复用了列表的加载态：同步期间按钮转圈并自动禁用，
            避免用户重复点击触发多次 IMAP 连接（163 对连接频率是有限制的）。 */}
        <Button icon={<SyncOutlined />} onClick={handleSync} loading={loading}>
          同步邮件
        </Button>
      </div>
      <Table
        // rowKey 必须显式指定。默认用数组下标当 key，
        // 一旦列表重新排序或插入新数据，React 会复用错行、
        // 出现「A 行的展开状态跑到 B 行上」这类诡异问题。
        rowKey="id"
        columns={columns}
        dataSource={data}
        loading={loading}
        // 只让表体滚动，表头和分页器始终可见（预算见上方 TABLE_SCROLL_Y 注释）
        scroll={{ y: TABLE_SCROLL_Y }}
        // 整行可点。手型光标由 EmailList.less 里的 .ant-table-row 规则给出，
        // 不再通过 onRow 返回内联 style——样式统一收在 less 文件里更好找。
        onRow={(record) => ({ onClick: () => navigate(`/emails/${record.id}`) })}
      />
    </div>
  )
}
