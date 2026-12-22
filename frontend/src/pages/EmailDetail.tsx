// ============================================================================
// 邮件详情页
//
// 一屏之内看完一封邮件的全部处理结果，并能就地干预：
//   上半部分：邮件元信息（主题/发件人/状态/意图/时间）+ 原文正文
//   下半部分：AI 生成的回复草稿，可直接编辑并保存
//   底部：重新生成 / 保存草稿 / 前往审核
//
// 这一页最需要注意的是「两份状态」的设计，见下面 email 与 draft 的注释。
// ============================================================================

import { useEffect, useState } from 'react'
import { useParams, useNavigate } from 'react-router-dom'
import { Card, Descriptions, Tag, Button, Space, Divider, message, Input } from 'antd'
import { PlayCircleOutlined, SendOutlined, SaveOutlined } from '@ant-design/icons'
import { fetchEmail, processEmail, updateDraft } from '../api'
import './EmailDetail.less'

// antd 的 Input.TextArea。解构出来是为了写起来短，
// 同时也是 antd 官方推荐的用法（Input.TextArea 在 tree-shaking 上没差别，
// 纯粹是可读性）。
const { TextArea } = Input

export default function EmailDetail() {
  // 路由参数。App.tsx 里注册的是 /emails/:id，这里的 id 就是邮件主键 UUID。
  // 类型是 string | undefined —— 路径匹配上了就一定有值，
  // 但 TS 没法从类型上保证这点，所以下面每次用之前都要判空。
  const { id } = useParams()
  const navigate = useNavigate()

  // -------------------------------------------------------------------------
  // 关键设计：email 和 draft 是两份状态，不是一份。
  //
  //   email —— 服务端真相。只在 loadData 成功后被整体替换，
  //            其中 email.draft_content 是「数据库里当前存着的草稿」。
  //   draft —— 编辑缓冲。用户在 TextArea 里每敲一个字都会更新它，
  //            但不会碰 email。
  //
  // 为什么要拆开：如果只有一个 draft 状态、加载时直接覆盖它，
  // 就没法判断「用户改过没有」——保存按钮只能永远可点，
  // 点了也不知道是真的有改动还是白写一次库。
  // 拆开之后，`draft === email.draft_content` 就是「没有未保存改动」的
  // 精确判据，保存按钮的 disabled 直接用它（见下面按钮处）。
  // -------------------------------------------------------------------------
  const [email, setEmail] = useState<any>(null)
  const [draft, setDraft] = useState('')
  // 同时覆盖「首次加载」和「重新生成」两种场景：
  // 两者都会让页面进入一段不可操作的等待期，用一个标志位就够了。
  const [loading, setLoading] = useState(false)

  // -------------------------------------------------------------------------
  // 拉取邮件详情。
  //
  // 后端这个接口不只返回 emails 表的字段，还 join 了最新草稿，
  // 额外带上 draft_id 和 draft_content——这样一次请求就能渲染整页，
  // 不用再单独调 /drafts/{id}。
  // -------------------------------------------------------------------------
  const loadData = async () => {
    // id 缺失时直接返回，不发请求。
    // 不判的话会请求 /emails/undefined，后端返回 404，白白多一次往返。
    if (!id) return
    setLoading(true)
    try {
      const res: any = await fetchEmail(id)
      setEmail(res.data)
      // 用服务端内容重置编辑缓冲。
      // `|| ''` 是必需的：还没生成过草稿时 draft_content 是 null，
      // TextArea 的 value 收到 null 会从「受控组件」退化成「非受控组件」，
      // React 会在控制台报警告，而且后续 onChange 可能不生效。
      setDraft(res.data.draft_content || '')
    } finally {
      // 不 catch：错误交给调用方处理，这里只保证 loading 一定会被清掉
      setLoading(false)
    }
  }

  // 依赖 [id]：切换路由参数（比如从详情页跳到另一封邮件的详情页）时重新加载。
  // 写成 [] 的话组件不会卸载重建，页面会一直显示上一封邮件的内容。
  useEffect(() => { loadData() }, [id])

  // -------------------------------------------------------------------------
  // 生成 / 重新生成草稿。
  //
  // 后端会跑完整的 LangGraph 流程，串行调两次大模型（意图识别 + 草稿生成），
  // 所以 api/index.ts 里这个请求单独把超时放宽到了 180 秒。
  //
  // 注意这里做了「乐观更新 + 重新加载」两步：
  //   setDraft(res.data?.draft_content)  先把新草稿填进编辑框，用户立刻能看到
  //   loadData()                          再拉一次，把 email 同步成最新的服务端状态
  // 只做第二步的话，TextArea 会有一小段时间显示旧内容；
  // 只做第一步的话 email.draft_content 还是旧的，保存按钮的 disabled 判断会出错。
  // -------------------------------------------------------------------------
  const handleProcess = async () => {
    if (!id) return
    setLoading(true)
    try {
      const res: any = await processEmail(id)
      setDraft(res.data?.draft_content || '')
      message.success('草稿已生成')
      loadData()
    } catch (e: any) {
      // 常见失败：DeepSeek 余额不足 / 超时 / 返回内容不是合法文本。
      // 后端把这些都转成了带 message 的业务异常，直接展示即可。
      message.error(e?.message || '处理失败')
    } finally {
      setLoading(false)
    }
  }

  // -------------------------------------------------------------------------
  // 保存人工修改后的草稿。
  //
  // 这一步只写 drafts 表并把 version +1，不改邮件状态、不创建审核记录。
  // 审核记录是后端跑流程时就已经建好的，所以保存完直接去审核台就能看到。
  // -------------------------------------------------------------------------
  const handleSave = async () => {
    // 没有草稿就没有 draft_id，无从保存。
    // 这里主动给一句 warning 而不是让按钮 disabled 掉：
    // 用户是「点了才被告知」还是「看到灰按钮自己猜」，前者体验更明确。
    if (!email?.draft_id) {
      message.warning('还没有草稿，请先生成')
      return
    }
    try {
      await updateDraft(email.draft_id, draft)
      message.success('草稿已保存')
      // 重新加载以刷新 email.draft_content，
      // 否则保存成功后按钮仍然处于「有未保存改动」的可点状态。
      loadData()
    } catch (e: any) {
      message.error(e?.message || '保存失败')
    }
  }

  // -------------------------------------------------------------------------
  // 加载中的占位。
  //
  // 提前 return，避免下面一大段 JSX 里到处写 email?.xxx。
  // 占位节点也必须带 flex-fill（email-detail-page__loading），
  // 否则 Content 的 flex 布局在这一帧没有可分配高度的子项，
  // 数据回来时会出现一次可见的高度跳动。
  // -------------------------------------------------------------------------
  if (!email) return <div className="email-detail-page__loading">加载中...</div>

  return (
    <div className="email-detail-page">
      {/* 返回列表。flexShrink:0 + alignSelf:flex-start 见 EmailDetail.less */}
      <Button onClick={() => navigate('/emails')} className="email-detail-page__back">
        返回
      </Button>

      {/* 详情内容较长，滚动发生在这一层容器里，页面整体不滚动 */}
      <div className="email-detail-page__scroll">
        <Card title="邮件详情" loading={loading}>
          {/* column={2} 两列排布；bordered 加边框，让「主题/发件人」这种
              键值对密集的信息更易读。接收时间单独 span={2} 占满整行，
              因为它后面没有别的字段了，留半行空白会显得排版没对齐。 */}
          <Descriptions column={2} bordered>
            <Descriptions.Item label="主题">{email.subject}</Descriptions.Item>
            <Descriptions.Item label="发件人">{email.sender}</Descriptions.Item>
            <Descriptions.Item label="状态">
              {/* 详情页的状态只用两种颜色区分：已发送（绿，终态）和其余（蓝，进行中）。
                  列表页那套七色映射在这里没必要——用户已经点进来了，
                  关心的是内容而不是流程位置。 */}
              <Tag color={email.status === 'sent' ? 'green' : 'blue'}>{email.status}</Tag>
            </Descriptions.Item>
            <Descriptions.Item label="意图">
              {email.intent ? <Tag color="blue">{email.intent}</Tag> : '-'}
            </Descriptions.Item>
            <Descriptions.Item label="接收时间" span={2}>
              {/* received_at 可能为 null（IMAP 头解析失败时），兜一个 '-' */}
              {email.received_at || '-'}
            </Descriptions.Item>
          </Descriptions>

          <Divider />
          <h3>邮件正文</h3>
          {/* white-space: pre-wrap 保留原文换行，见 EmailDetail.less 的注释 */}
          <div className="email-detail-page__body">
            {email.body_text || '(无纯文本内容)'}
          </div>

          <Divider />
          <h3>回复草稿</h3>
          {/* rows={10} 固定初始高度。TextArea 默认开了自动高度，
              但这里内容长短差异极大（一句话到几百字），
              固定行数能让页面结构稳定，不会因为草稿长短把按钮推到屏幕外。
              value 用 draft（编辑缓冲），onChange 只改 draft，不碰 email。 */}
          <TextArea rows={10} value={draft} onChange={(e) => setDraft(e.target.value)} />

          <Divider />
          <Space>
            <Button icon={<PlayCircleOutlined />} onClick={handleProcess} loading={loading}>
              {/* 文案随状态切换：已经有草稿时这是「重跑一次」，
                  用户需要知道点下去会覆盖当前内容。 */}
              {email.draft_content ? '重新生成' : '生成草稿'}
            </Button>
            <Button
              icon={<SaveOutlined />}
              onClick={handleSave}
              // 两个禁用条件，任一成立就灰掉：
              //   !email.draft_id           还没有草稿记录，没有可写入的目标
              //   draft === draft_content   内容跟服务端一模一样，保存是空操作
              // 第二条正是「email / draft 双状态」设计换来的收益：
              // 用户改了一个字按钮就亮，改回去就灰，反馈非常直接。
              disabled={!email.draft_id || draft === (email.draft_content || '')}
            >
              保存草稿
            </Button>
            {/* 前往审核。
                这里只做跳转，不调用任何「提交审核」接口——
                审核记录是后端 process_service 在生成草稿时就自动创建的，
                草稿一进库就已经躺在审核台的待审列表里了。
                如果这里再调一次提交接口，会产生第二条重复的待审记录。 */}
            <Button type="primary" icon={<SendOutlined />} onClick={() => navigate('/reviews')}>
              前往审核
            </Button>
          </Space>
        </Card>
      </div>
    </div>
  )
}
