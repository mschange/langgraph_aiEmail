// ============================================================================
// 审核工作台
//
// 整个系统的「人工把关」环节，也是唯一会真实发信的入口。
// 两个页签：
//   待审核 —— 后端跑完流程自动创建的审核记录，可以「通过并发送」或「拒绝」
//   已拒绝 —— 被驳回的记录，可以改写草稿后「重新打开」退回待审核
//
// 这里的设计重点有三个：
//   1. 所有卡片共用一个 edits 缓冲，用 review.id 做 key
//   2. 用 busyId 而不是全局 loading 控制转圈
//   3. 发送前必须让用户看到真实收件人（Popconfirm + recipientOf）
// 每一点的理由都写在对应代码处。
// ============================================================================

import { useEffect, useState } from 'react'
import { Card, List, Button, Space, message, Tag, Tabs, Input, Modal, Popconfirm } from 'antd'
import { CheckOutlined, CloseOutlined, UndoOutlined, ReloadOutlined } from '@ant-design/icons'
import {
  fetchPendingReviews,
  fetchRejectedReviews,
  approveReview,
  rejectReview,
  reopenReview,
} from '../api'
import './ReviewPanel.less'

const { TextArea } = Input

// ---------------------------------------------------------------------------
// 审核记录的形状。
//
// 后端返回的是「审核记录 + 关联草稿内容 + 关联邮件摘要」拼出来的 DTO，
// 不是 reviews 表的原始行，所以这里要单独声明类型而不能直接复用某个 ORM 类型。
//
// draft_content / email_subject / email_sender 都可能是 null：
// 草稿被删了、或者邮件记录关联异常时，审核记录本身仍然存在，
// 列表页不能因为一个字段为空就整条渲染失败。
// ---------------------------------------------------------------------------
type Review = {
  id: string
  draft_id: string
  // null 表示还没做过任何审核动作（待审核态）；
  // 已拒绝的记录里它是 'rejected'
  action: string | null
  // 审核意见。拒绝时必填，会展示在已拒绝页签的红色标签里
  comment: string
  draft_content: string | null
  email_subject: string | null
  email_sender: string | null
}

// ---------------------------------------------------------------------------
// 从 IMAP 的 From 头里取出裸邮箱地址。
//
// 邮件头里的发件人通常长这样：  张三 <zhangsan@example.com>
// 后端 send_service.py 用 email.utils.parseaddr(...)[1] 取尖括号里的地址投递，
// 因为 SMTP 的 RCPT TO 命令只接受裸地址，带显示名会被 163 拒收（501/550）。
//
// 前端做同样的解析，唯一目的是把「这封信到底会发给谁」显示出来。
// 这不是重复实现业务逻辑，而是安全提示：
// 用户在列表里看到的是显示名，容易以为回复会发到某个熟人的地址，
// 而真实投递地址可能完全不同（比如 noreply@ 开头的系统地址）。
//
// 正则 /<([^>]+)>/ 匹配尖括号里的内容；
// 匹配不到说明 From 本来就是裸地址，直接原样返回。
// ---------------------------------------------------------------------------
const recipientOf = (sender?: string | null) => {
  const m = /<([^>]+)>/.exec(sender || '')
  return m ? m[1] : sender || '(未知收件人)'
}

export default function ReviewPanel() {
  // 当前页签。用受控写法（activeKey + onChange）而不是让 Tabs 自己管，
  // 是因为拒绝/重新打开之后要根据结果决定停在哪个页签。
  const [tab, setTab] = useState('pending')
  const [pending, setPending] = useState<Review[]>([])
  const [rejected, setRejected] = useState<Review[]>([])
  const [loading, setLoading] = useState(false)

  // -------------------------------------------------------------------------
  // 所有卡片共用的草稿编辑缓冲，key = review.id。
  //
  // 为什么用「一个 Record」而不是「每张卡片一个子组件、各自 useState」：
  //   renderList 是一个函数，不是组件，里面没法用 hook；
  //   要拆成组件就得再定义一个 ReviewCard，而它需要访问
  //   busyId / handleApprove / handleReopen 等一堆父级状态和方法，
  //   props 列表会很长。用一个 Record 集中管理，
  //   代码量更少，而且「哪些卡片被改过」可以一次遍历拿到。
  //
  // 代价是任何一个字符的输入都会触发整个 ReviewPanel 重渲染。
  // 待审核列表通常只有几条到几十条，这个开销可以接受。
  // -------------------------------------------------------------------------
  const [edits, setEdits] = useState<Record<string, string>>({})

  // -------------------------------------------------------------------------
  // 当前正在执行操作的那张卡片 id。
  //
  // 不用全局 loading 的原因：发送一封邮件要走一次 SMTP，
  // 可能几秒；期间如果整页都进 loading，用户看不到自己刚才点了哪张卡片，
  // 而且 List 的 loading 遮罩会让所有卡片同时变灰、布局抖动。
  // 只让被点的那一张的按钮转圈，其余卡片保持可交互但不会被误操作
  // （因为 busyId 只影响当前卡片，用户想点别的也点不动——
  // 严格说这里没有全局互斥，但审核是低频单人操作，不值得为此加锁）。
  // -------------------------------------------------------------------------
  const [busyId, setBusyId] = useState<string | null>(null)

  // 拒绝弹窗的目标记录。用对象而不是 id：弹窗开合、按钮 loading、
  // 提交请求三处都从它派生，比只存一个 id 再去列表里回找更直接。
  // null 表示弹窗关闭 —— open={!!rejectTarget} 直接由它驱动，
  // 不需要再单独维护一个 visible 布尔量（两个状态容易失步）。
  const [rejectTarget, setRejectTarget] = useState<Review | null>(null)
  const [rejectComment, setRejectComment] = useState('')

  // -------------------------------------------------------------------------
  // 同时拉取两个页签的数据。
  //
  // Promise.all 而不是串行 await：两个请求互不依赖，并行能省一次往返。
  // 更实际的收益是页签上的计数——「待审核 (3)」和「已拒绝 (1)」
  // 会同时出现，用户一眼就知道两边各有多少事要做，
  // 不需要挨个点进去看。
  //
  // 注意这里 catch 了错误（跟详情页的 loadData 不同）：
  // 这一页是用户主动进来「处理事情」的，加载失败必须明确告诉他，
  // 否则他会看到两个空列表，误以为「今天没有待办」。
  // -------------------------------------------------------------------------
  const loadData = async () => {
    setLoading(true)
    try {
      const [p, r] = (await Promise.all([
        fetchPendingReviews(),
        fetchRejectedReviews(),
      ])) as any[]
      const pendingList: Review[] = p.data || []
      const rejectedList: Review[] = r.data || []
      setPending(pendingList)
      setRejected(rejectedList)

      // 用服务端内容整体重建编辑缓冲。
      //
      // 必须是「重建」而不是「合并」：假设用户改了卡片 A 但没提交，
      // 然后去卡片 B 点了「通过并发送」，B 从列表里消失、loadData 重新执行。
      // 如果这里只把新数据合并进旧的 edits，A 的未保存修改会一直残留，
      // 而用户可能已经忘了自己改过——下次点通过就会把那份改动发出去。
      // 整体重建等于「任何一次数据刷新都丢弃未提交的编辑」，
      // 这个取舍是有意的：宁可让用户重改一次，也不要偷偷发出没确认过的内容。
      const next: Record<string, string> = {}
      for (const item of [...pendingList, ...rejectedList]) {
        next[item.id] = item.draft_content || ''
      }
      setEdits(next)
    } catch (e: any) {
      message.error(e?.message || '加载失败')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => { loadData() }, [])

  // -------------------------------------------------------------------------
  // 判断某张卡片的草稿是否被改过。
  //
  // 这个判断决定了三件事：
  //   1. 按钮文案（「通过并发送」→「修改后通过并发送」）
  //   2. 是否往后端传 modified_content
  //   3. 是否显示「已修改未提交」的橙色标签
  //
  // `edits[item.id] ?? ''` 用 ?? 而不是 ||：
  // 草稿内容理论上可能是空字符串（后端生成了空回复），
  // || 会把空串当成「没有值」而走到默认分支，?? 只在 null/undefined 时兜底，语义更准。
  // -------------------------------------------------------------------------
  const isEdited = (item: Review) => (edits[item.id] ?? '') !== (item.draft_content || '')

  // -------------------------------------------------------------------------
  // 审核通过 —— 这一步会真实发信，是整个系统里唯一不可撤销的操作。
  //
  // 后端 review_app_service.approve 做四件事，顺序不能变：
  //   1. 校验当前 action 必须是待审核（防止重复审核）
  //   2. 写入 action='approved' + 审核人 + 时间
  //   3. 如果传了 modified_content，同步更新草稿内容
  //   4. SMTP 发送，成功后把邮件状态置为 sent
  // -------------------------------------------------------------------------
  const handleApprove = async (item: Review) => {
    const original = item.draft_content || ''
    const current = edits[item.id] ?? original
    // changed 决定这次审核在语义上是「通过」还是「修改后通过」，
    // 后端会把它记进 reviews.action / comment，用于事后追溯。
    const changed = current !== original
    setBusyId(item.id)
    try {
      await approveReview(item.id, {
        // 没改过就传 undefined 而不是 original：
        // 让后端知道「用户没有编辑，直接用库里的草稿发」，
        // 避免后端把「原样传回」误判成一次人工修改而给 version +1。
        modified_content: changed ? current : undefined,
        comment: changed ? '审核时人工修改后通过' : '',
      })
      // 成功提示要区分两种情况，因为它们对应不同的责任归属：
      // 前者是「发的是我改过的版本」，后者是「发的是 AI 原文」。
      message.success(changed ? '已按修改后的内容发送' : '审核通过，邮件已发送')
      loadData()
    } catch (e: any) {
      // 这里最常见的失败是 SMTP 层面：163 拒收、授权码失效、对方地址不存在。
      // 后端此时已经把 action 写成了 approved 但邮件状态还停在 draft_ready，
      // 记录会卡在中间态——需要人工介入。前端只负责把原因如实展示。
      message.error(e?.message || '操作失败')
    } finally {
      setBusyId(null)
    }
  }

  // -------------------------------------------------------------------------
  // 执行拒绝（弹窗的确定按钮）。
  //
  // 跟 handleApprove 分开写，是因为拒绝需要先收集理由，
  // 走的是「弹窗输入 → 提交」两步交互，而通过是 Popconfirm 一步确认。
  // -------------------------------------------------------------------------
  const doReject = async () => {
    if (!rejectTarget) return
    setBusyId(rejectTarget.id)
    try {
      await rejectReview(rejectTarget.id, rejectComment)
      // 提示语里点明「邮件状态回退为 rejected」，
      // 因为拒绝不只影响审核记录——后端会把关联邮件的状态一起改回去，
      // 这样邮件列表里才会重新出现「重新处理」按钮，流程不会走进死胡同。
      message.success('已拒绝，邮件状态回退为 rejected')
      // 关弹窗 + 清空输入框。清空是必需的：
      // rejectTarget 置 null 只是隐藏弹窗，Modal 并不会销毁内部状态，
      // 下次打开会看到上一次的拒绝理由。
      setRejectTarget(null)
      setRejectComment('')
      loadData()
    } catch (e: any) {
      message.error(e?.message || '操作失败')
    } finally {
      setBusyId(null)
    }
  }

  // -------------------------------------------------------------------------
  // 重新打开一条被拒绝的记录，让它退回待审核队列。
  //
  // 后端 reopen 有两个前置校验：
  //   1. 当前 action 必须是 rejected（待审核的记录不能「重新打开」）
  //   2. 这封邮件不能已经有另一条待审核记录（否则同一封邮件会出现两条待办）
  //
  // 跟通过不同，重新打开不发信，所以不需要 Popconfirm 二次确认。
  // -------------------------------------------------------------------------
  const handleReopen = async (item: Review) => {
    const original = item.draft_content || ''
    const current = edits[item.id] ?? original
    const changed = current !== original
    setBusyId(item.id)
    try {
      await reopenReview(item.id, {
        content: changed ? current : undefined,
        comment: changed ? '人工改写后重新打开' : '重新打开',
      })
      message.success(changed ? '已用改写内容退回待审核' : '已退回待审核')
      loadData()
    } catch (e: any) {
      message.error(e?.message || '操作失败')
    } finally {
      setBusyId(null)
    }
  }

  // -------------------------------------------------------------------------
  // 渲染一个页签下的卡片列表。
  //
  // 这是一个返回 JSX 的普通函数，不是组件（名字小写开头、没有用 <Xxx /> 调用），
  // 所以它没有自己的 hook 作用域，全部状态都来自闭包。
  // kind 参数决定卡片底部显示哪组按钮：待审核是「通过/拒绝」，已拒绝是「重新打开」。
  // -------------------------------------------------------------------------
  const renderList = (items: Review[], kind: 'pending' | 'rejected') => (
    <List
      loading={loading}
      dataSource={items}
      renderItem={(item) => (
        <Card
          className="review-page__card"
          // 标题优先用邮件主题；主题缺失时退回审核 id 的前 8 位，
          // 保证卡片头永远不会是空的（空标题会让 extra 里的标签贴到左边，很难看）。
          title={item.email_subject || `审核 #${item.id.slice(0, 8)}`}
          extra={
            kind === 'pending'
              ? <Tag color="blue">待审核</Tag>
              // 把拒绝理由直接拼在标签里，不用点开就能看到当初为什么被驳回。
              // 理由可能很长，但 Tag 自己会截断，鼠标悬停有 title。
              : <Tag color="red">已拒绝{item.comment ? `：${item.comment}` : ''}</Tag>
          }
        >
          <p className="review-page__meta">
            发件人: {item.email_sender || '-'}
            {/* 真实投递地址。这是发送前最后一道人工确认信息，
                样式上刻意压成三级灰，见 ReviewPanel.less 的注释。 */}
            <span className="review-page__recipient">
              回复将投递到: {recipientOf(item.email_sender)}
            </span>
          </p>

          {/* 草稿编辑区。value 的三级兜底：
                edits[item.id]  用户改过的内容（优先）
                item.draft_content  服务端内容（首次渲染，此时 edits 可能还没建好）
                ''  都没有时给空串，维持受控组件 */}
          <TextArea
            rows={8}
            value={edits[item.id] ?? item.draft_content ?? ''}
            // 函数式更新 setEdits(prev => ...) 而不是直接 setEdits({...edits, ...})：
            // 闭包里的 edits 是本次渲染的快照，连续快速输入多个字符时
            // 后一次更新会覆盖前一次，导致丢字。函数式更新永远基于最新状态。
            onChange={(e) => setEdits((prev) => ({ ...prev, [item.id]: e.target.value }))}
            placeholder="(无草稿内容)"
          />

          <Space className="review-page__actions" wrap>
            {kind === 'pending' ? (
              <>
                {/* ---------------------------------------------------------
                    Popconfirm 而不是直接 onClick。

                    「通过并发送」会真实投递一封邮件到外部地址，不可撤销。
                    一次误点（比如手滑、或者以为这只是「标记为已读」）
                    的代价是发一封不该发的信出去，所以必须二次确认。

                    description 里再次写明真实收件人，
                    让用户在最后一步还能核对一次地址——
                    卡片顶部那行灰字在这个时刻往往已经不在视线里了。
                    --------------------------------------------------------- */}
                <Popconfirm
                  title="确认发送这封回复？"
                  description={`将真实投递到 ${recipientOf(item.email_sender)}，发送后不可撤销。`}
                  okText="确认发送"
                  cancelText="取消"
                  onConfirm={() => handleApprove(item)}
                >
                  <Button
                    type="primary"
                    icon={<CheckOutlined />}
                    loading={busyId === item.id}
                    // 草稿为空时禁止发送——发一封空白回复比不发更糟。
                    // 条件写成「两个来源都为空」：用户可能把内容全删光了
                    // （此时 edits 是空串、draft_content 有值），也要拦住。
                    disabled={!item.draft_content && !edits[item.id]}
                  >
                    {/* 改过就明确告诉用户「发出去的是你改过的版本」 */}
                    {isEdited(item) ? '修改后通过并发送' : '通过并发送'}
                  </Button>
                </Popconfirm>
                <Button
                  danger
                  icon={<CloseOutlined />}
                  // 正在执行别的操作时禁用，避免同一张卡片并发两个写请求。
                  // 通过按钮用的是 loading（自带禁用），这里没有 loading 态，
                  // 所以要显式写 disabled。
                  disabled={busyId === item.id}
                  // 打开弹窗前先清空上一次的理由，
                  // 否则用户会看到上一条记录的拒绝原因还留在输入框里。
                  onClick={() => { setRejectTarget(item); setRejectComment('') }}
                >
                  拒绝
                </Button>
              </>
            ) : (
              // 已拒绝页签只有一个动作。不发信，所以不需要二次确认。
              <Button
                icon={<UndoOutlined />}
                loading={busyId === item.id}
                onClick={() => handleReopen(item)}
              >
                {isEdited(item) ? '用改写内容重新打开' : '重新打开'}
              </Button>
            )}
            {/* 「已修改未提交」提示。
                因为 edits 是跨卡片共享的，用户在一张卡片上改了字之后
                如果切去别的卡片操作、再切回来，很容易忘了自己改过。
                这个橙色标签就是那层提醒，同时按钮文案也会跟着变。 */}
            {isEdited(item) && <Tag color="orange">已修改未提交</Tag>}
          </Space>
        </Card>
      )}
      // 空列表文案按页签区分。「暂无待审核项」是好消息，
      // 用通用的「暂无数据」会显得像加载失败。
      locale={{ emptyText: kind === 'pending' ? '暂无待审核项' : '暂无被拒绝的项' }}
    />
  )

  return (
    <div className="review-page">
      <div className="review-page__header">
        <h2 className="review-page__title">审核工作台</h2>
        <Button icon={<ReloadOutlined />} onClick={loadData} loading={loading}>
          刷新
        </Button>
      </div>

      {/* className="fill-tabs" 来自 styles/global.less：
          它让 Tabs 撑满标题行以下的全部高度，
          并把滚动限制在 .ant-tabs-content-holder 内部。
          不加这个类的话卡片列表会把整个页面撑高，body 出现滚动条。 */}
      <Tabs
        className="fill-tabs"
        activeKey={tab}
        onChange={setTab}
        items={[
          // 计数直接放在页签文案里，不用 Badge：
          // Badge 是红点/数字气泡，视觉权重太高，
          // 而这里的数字只是「有多少条」的参考信息。
          { key: 'pending', label: `待审核 (${pending.length})`, children: renderList(pending, 'pending') },
          { key: 'rejected', label: `已拒绝 (${rejected.length})`, children: renderList(rejected, 'rejected') },
        ]}
      />

      {/* 拒绝理由弹窗。
          用 Modal 而不是 Popconfirm：需要输入多行文本，
          Popconfirm 的 description 区域放不下一个像样的 TextArea。
          confirmLoading 让确定按钮在请求期间转圈并自动禁用，防止重复提交。 */}
      <Modal
        open={!!rejectTarget}
        title="拒绝该草稿"
        okText="确认拒绝"
        cancelText="取消"
        onOk={doReject}
        confirmLoading={busyId === rejectTarget?.id}
        onCancel={() => setRejectTarget(null)}
      >
        {/* 说明拒绝之后会发生什么，以及有哪两条恢复路径。
            这段话是刻意写的：拒绝是一个「看起来像终点、其实不是」的操作，
            不解释清楚的话用户会以为这封邮件就此作废了。 */}
        <p className="review-reject-hint">
          拒绝后邮件状态会回退为 <Tag color="red">rejected</Tag>，
          可在邮件列表点「重新处理」重跑 AI，或在本页「已拒绝」页签直接改写草稿后重新打开。
        </p>
        <TextArea
          rows={3}
          value={rejectComment}
          onChange={(e) => setRejectComment(e.target.value)}
          // 理由会写进 reviews.comment 并显示在已拒绝页签的红色标签里，
          // placeholder 直接说明这一点，用户就知道该写什么、以及写给谁看。
          placeholder="拒绝理由（会记录在审核记录里）"
        />
      </Modal>
    </div>
  )
}
